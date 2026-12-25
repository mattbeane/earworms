"""Loopback-only score editor. Run this file from the project directory."""

import json
import logging
import os
import re
import threading
from hashlib import sha256
from pathlib import Path
from typing import Literal
from uuid import uuid4

import numpy as np
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from starlette.concurrency import run_in_threadpool

from notation import Score, midi, render, score_xml
from vocals import RATE, assign_words, decode, draft, recognize, save_wav

ROOT = Path(__file__).resolve().parent
HOME = Path(os.getenv("EARWORMS_DATA", ROOT / ".local")).resolve()
HOME.mkdir(mode=0o700, parents=True, exist_ok=True)
STATE = HOME / "score.json"
MODEL = HOME / "whisper.bin"
PORT = int(os.getenv("EARWORMS_PORT", "4177"))
app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
guard = threading.Lock()


def write(path, doc):
    tmp = path.with_suffix("." + uuid4().hex + ".tmp")
    tmp.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n")
    tmp.replace(path)


def read():
    raw = STATE.read_bytes() if STATE.exists() else b"{}"
    return sha256(raw).hexdigest(), Score.model_validate_json(raw)


def info():
    rev, score = read()
    return {"revision": rev, "score": score, "svg": render(score), "speech": MODEL.exists()}


@app.middleware("http")
async def local(request: Request, call_next):
    host = request.headers.get("host", "")
    if host not in [f"localhost:{PORT}", f"127.0.0.1:{PORT}"]:
        return Response(status_code=403)
    if (
        request.headers.get("origin") not in [None, "http://" + host]
        or request.headers.get("sec-fetch-site") == "cross-site"
        and request.url.path.startswith("/api")
    ):
        return Response(status_code=403)
    if request.method not in ["GET", "HEAD"] and request.headers.get("X-Earworms") != "local":
        return Response(status_code=403)
    r = await call_next(request)
    r.headers["Cache-Control"] = "no-store"
    r.headers["Permissions-Policy"] = "microphone=(self)"
    r.headers["Content-Security-Policy"] = (
        "default-src 'self'; media-src 'self' blob:; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'; object-src 'none'"
    )
    return r


@app.exception_handler(ValueError)
async def value_error(request, exc):
    return JSONResponse(status_code=422, content={"detail": str(exc)[:250]})


@app.get("/api/score")
async def score():
    return info()


@app.get("/api/revision")
async def revision():
    return read()[0]


class Update(BaseModel):
    revision: str
    score: Score


@app.put("/api/score")
async def update(data: Update):
    current, prior = read()
    if data.revision != current:
        raise HTTPException(409, "Score changed in another window. Reload to see the latest version.")
    for p in data.score.parts:
        if p.audio and not (HOME / p.audio).is_file():
            raise HTTPException(422, "Take not found.")
    svg = render(data.score)
    if data.score != prior:
        history = HOME / "history"
        history.mkdir(exist_ok=True)
        write(history / (current + ".json"), prior.model_dump())
        write(STATE, data.score.model_dump())
    return {"score": data.score, "revision": read()[0], "svg": svg, "speech": MODEL.exists()}


@app.get("/api/download/{kind}")
async def download(kind: Literal["musicxml", "mid"]):
    s = read()[1]
    if not s.parts:
        raise HTTPException(400, "Add a part first.")
    return Response(
        score_xml(s) if kind == "musicxml" else midi(s),
        media_type="application/octet-stream",
        headers={"Content-Disposition": 'attachment; filename="earworm.' + kind + '"'},
    )


@app.get("/api/audio/{name}")
async def audio(name: str):
    if not re.fullmatch(r"[0-9a-f]{32}\.wav", name) or not (HOME / name).is_file():
        raise HTTPException(404)
    return FileResponse(HOME / name, media_type="audio/wav")


@app.get("/api/takes")
async def takes():
    return [
        json.loads(p.read_text())
        for p in sorted(HOME.glob("take-*.json"), key=lambda f: f.stat().st_mtime, reverse=True)[:80]
    ]


def analyze(data, action, mode, bars, index, score):
    # A single worker owns the local speech model.
    with guard:
        y = decode(data)
        if action == "dictate":
            if not MODEL.exists():
                raise ValueError("Add a local speech model or use keyboard dictation.")
            return {"text": recognize(MODEL, y)}
        width = round(RATE * 240 / score.bpm)
        ref = score.parts[index].notes if 0 <= index < len(score.parts) else None
        if mode == "match" and not ref:
            raise ValueError("Select a part with notes to match its rhythm.")
        if action == "import":
            active = np.flatnonzero(abs(y) > 0.08 * np.max(abs(y)))
            if len(active):
                y = y[max(0, active[0] - int(0.015 * RATE)) :]
        result = []
        for i in range(bars):
            chunk = y[i * width : (i + 1) * width]
            if len(chunk) < 0.1 * RATE:
                break
            chunk = np.pad(chunk, (0, width - len(chunk)))
            if np.max(abs(chunk)) < 0.002:
                continue
            name = uuid4().hex
            save_wav(HOME / (name + ".wav"), chunk)
            notes = draft(chunk, score.bpm, ref if mode == "match" else None)
            text = ""
            if mode != "match" and notes and MODEL.exists():
                try:
                    text = recognize(MODEL, chunk)
                except Exception:
                    logging.getLogger(__name__).exception("Local lyric recognition failed")
                if text:
                    assign_words(notes, text)
            item = {
                "audio": name + ".wav",
                "bpm": score.bpm,
                "notes": [n.model_dump() for n in notes],
                "transcript": text,
                "cycle": i + 1,
                "trimmed": bool(action == "import" and len(y) > width + 0.05 * RATE),
            }
            write(HOME / ("take-" + name + ".json"), item)
            result.append(item)
        if not result:
            raise ValueError("No sound detected. Check your microphone input and try again.")
        return result


@app.post("/api/capture")
async def capture(
    request: Request,
    action: Literal["record", "import", "dictate"] = "record",
    mode: Literal["free", "match"] = "free",
    bars: int = 1,
    index: int = 0,
):
    if not 1 <= bars <= 8:
        raise HTTPException(400, "Choose 1–8 loops.")
    data = bytearray()
    async for block in request.stream():
        data.extend(block)
        if len(data) > 15_000_000:
            raise HTTPException(413, "Use a clip smaller than 15 MB.")
    return await run_in_threadpool(analyze, bytes(data), action, mode, bars, index, read()[1])


app.mount("/", StaticFiles(directory=ROOT / "web", html=True))
if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="127.0.0.1", port=PORT, access_log=False)
