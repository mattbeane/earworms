"""Loopback-only score editor and song library. Run this file from the project directory."""

import json
import logging
import os
import re
import subprocess
import threading
import time
from hashlib import sha256
from pathlib import Path
from typing import Literal
from uuid import uuid4

import numpy as np
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from pydantic import Field as PydanticField
from starlette.concurrency import run_in_threadpool

from fullsong import Flash, Order, Rating, Shelf, staff
from importers import from_midi, from_musicxml
from listen import track
from notation import BAR, BARS_MAX, Clip, Label, Part, Score, midi, q, render, score_xml
from vocals import (
    RATE,
    comes_round,
    decode,
    draft,
    evenly,
    for_models,
    from_downbeat,
    on_grid,
    recognize,
    save_wav,
    sung,
)

ROOT = Path(__file__).resolve().parent
HOME = Path(os.getenv("EARWORMS_DATA", ROOT / ".local")).resolve()
HOME.mkdir(mode=0o700, parents=True, exist_ok=True)
# The larger speech model hears singing better, when it's there. The aligner finds where each syllable is sung.
MODEL = next(
    (HOME / name for name in ["whisper-turbo.bin", "whisper.bin"] if (HOME / name).is_file()),
    HOME / "whisper.bin",
)
ALIGNER = HOME / "aligner.pt"
PORT = int(os.getenv("EARWORMS_PORT", "4177"))
# Where recordings wait to be imported: a folder to drag them into, and Voice Memos' own when macOS lets us read it.
INBOX = Path(os.getenv("EARWORMS_INBOX", Path.home() / "Music" / "Earworms Inbox"))
VOICE_MEMOS = Path(
    os.getenv(
        "EARWORMS_VOICE_MEMOS",
        Path.home() / "Library/Group Containers/group.com.apple.VoiceMemos.shared/Recordings",
    )
)
SOUNDS = {
    ".m4a",
    ".qta",
    ".mp4",
    ".mp3",
    ".wav",
    ".aif",
    ".aiff",
    ".caf",
    ".flac",
    ".webm",
    ".ogg",
    ".aac",
}
# The first song keeps its place at the top of the data folder. Every other lives in songs/<id>/.
FIRST = "main"
app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
guard = threading.Lock()


def write(path, doc):
    tmp = path.with_suffix("." + uuid4().hex + ".tmp")
    tmp.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n")
    tmp.replace(path)


def folder(song):
    if song == FIRST:
        return HOME
    if not re.fullmatch(r"[0-9a-f]{12}", song) or not (HOME / "songs" / song / "score.json").is_file():
        raise HTTPException(404, "There is no such song.")
    return HOME / "songs" / song


def read(song=FIRST):
    state = folder(song) / "score.json"
    raw = state.read_bytes() if state.exists() else b"{}"
    return sha256(raw).hexdigest(), Score.model_validate_json(raw)


class Meta(BaseModel):
    """What the library knows of a song beyond its notes."""

    made: float = 0
    shelved: bool = False
    # The song this one is another version of.
    version_of: str | None = None
    # The recording it was drafted from: its name, when it was made, the whole take and the words heard in it.
    source: str | None = None
    recorded: float | None = None
    audio: str | None = None
    seconds: float = 0
    heard: str = ""
    # Whatever its maker wrote when they threw it in: a line, a title, what it's for.
    note: str = PydanticField(default="", max_length=4000)


def meta(song):
    path = folder(song) / "meta.json"
    if path.is_file():
        return Meta.model_validate_json(path.read_bytes())
    state = folder(song) / "score.json"
    return Meta(made=state.stat().st_mtime if state.exists() else 0)


def save(song, score, prior=None):
    """Writes a song's score, keeping the one before it in its history."""
    home = folder(song)
    if prior is not None:
        history = home / "history"
        history.mkdir(exist_ok=True)
        write(history / (read(song)[0] + ".json"), prior.model_dump())
    write(home / "score.json", score.model_dump())


def make(score, about, song=None):
    song = song or uuid4().hex[:12]
    home = HOME / "songs" / song
    home.mkdir(parents=True, exist_ok=True)
    write(home / "meta.json", about.model_dump())
    write(home / "score.json", score.model_dump())
    return song


def info(song=FIRST):
    rev, score = read(song)
    return {
        "song": song,
        "revision": rev,
        "score": score,
        "svg": render(score),
        "speech": MODEL.exists(),
        "about": meta(song),
    }


def row(song):
    _, score = read(song)
    state = folder(song) / "score.json"
    about = meta(song)
    return {
        "song": song,
        "title": score.title,
        "bpm": score.bpm,
        "bars": score.bars,
        "voices": [p.name for p in score.parts],
        "words": " ".join(n.word for p in score.parts[:1] for n in p.notes if n.word).replace("- ", "")[
            :160
        ],
        "changed": state.stat().st_mtime if state.exists() else 0,
        **about.model_dump(
            include={"made", "shelved", "version_of", "source", "recorded", "seconds", "heard", "note"}
        ),
    }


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
        "default-src 'self'; media-src 'self' blob:; img-src 'self' data:; style-src 'self' 'unsafe-inline'; object-src 'none'; "
        # Pi shows this page inside its own, from an address on this computer. Nobody else may.
        "frame-ancestors 'self' http://127.0.0.1:* http://localhost:* http://*.localhost:*"
    )
    return r


@app.exception_handler(ValueError)
async def value_error(request, exc):
    return JSONResponse(status_code=422, content={"detail": str(exc)[:250]})


@app.get("/api/score")
async def score(song: str = FIRST):
    return info(song)


@app.get("/api/revision")
async def revision(song: str = FIRST):
    return read(song)[0]


class Update(BaseModel):
    revision: str
    score: Score


def check_takes(score):
    for p in score.parts:
        for clip in p.clips:
            if not (HOME / clip.audio).is_file():
                raise HTTPException(422, "Take not found.")


@app.put("/api/score")
async def update(data: Update, song: str = FIRST):
    current, prior = read(song)
    if data.revision != current:
        raise HTTPException(409, "Score changed in another window. Reload to see the latest version.")
    check_takes(data.score)
    render(data.score)  # refuses what can't be engraved before anything is written
    if data.score != prior:
        save(song, data.score, prior)
    return info(song)


@app.get("/api/songs")
async def songs():
    known = [p.parent.name for p in (HOME / "songs").glob("*/score.json")]
    if (HOME / "score.json").exists() or not known:
        known.append(FIRST)
    return sorted((row(song) for song in known), key=lambda r: r["changed"], reverse=True)


class NewSong(BaseModel):
    title: Label = "Untitled"
    # Another version of this song, starting from its score as it is now.
    version_of: str | None = None
    note: str = PydanticField(default="", max_length=4000)


@app.post("/api/songs")
async def new_song(data: NewSong):
    score, about = Score(title=data.title), Meta(made=time.time(), note=data.note)
    if data.version_of:
        score = read(data.version_of)[1].model_copy(update={"title": data.title})
        source = meta(data.version_of)
        about = source.model_copy(
            update={
                "made": time.time(),
                "shelved": False,
                "version_of": source.version_of or data.version_of,
            }
        )
    return row(make(score, about))


class Shelved(BaseModel):
    shelved: bool


@app.post("/api/songs/{song}/shelf")
async def shelve(song: str, data: Shelved):
    write(folder(song) / "meta.json", meta(song).model_copy(update=data.model_dump()).model_dump())
    return row(song)


@app.get("/api/download/{kind}")
async def download(
    kind: Literal["musicxml", "mid", "svg"], song: str = FIRST, voice: int | None = None
):
    s = read(song)[1]
    if not s.parts:
        raise HTTPException(400, "Add a part first.")
    if voice is not None:
        # One voice's own copy, as its singer gets.
        if not 0 <= voice < len(s.parts):
            raise HTTPException(404)
        s = s.model_copy(update={"parts": [s.parts[voice]]})
    made = {"musicxml": score_xml, "mid": midi, "svg": render}[kind](s)
    name = re.sub(r"[^\w -]", "", s.title.encode("ascii", "ignore").decode()).strip() or "earworm"
    return Response(
        made,
        media_type="application/octet-stream",
        headers={"Content-Disposition": f'attachment; filename="{name}.{kind}"'},
    )


@app.get("/api/audio/{name}")
async def audio(name: str):
    if not re.fullmatch(r"[0-9a-f]{32}\.wav", name) or not (HOME / name).is_file():
        raise HTTPException(404)
    return FileResponse(HOME / name, media_type="audio/wav")


@app.get("/api/takes")
async def takes(song: str = FIRST):
    folder(song)
    found = []
    for p in sorted(HOME.glob("take-*.json"), key=lambda f: f.stat().st_mtime, reverse=True):
        item = json.loads(p.read_text())
        # Takes from before there were several songs belong to the first.
        if item.get("song", FIRST) == song:
            found.append({"bars": 1, **item})
        if len(found) == 80:
            break
    return found


def words_in(y):
    try:
        return recognize(MODEL, y)
    except Exception:
        logging.getLogger(__name__).exception("Local lyric recognition failed")
        return ""


def analyze(data, action, mode, loops, index, song):
    # A single worker owns the local speech model.
    with guard:
        score = read(song)[1]
        y = decode(data)
        if action == "dictate":
            if not MODEL.exists():
                raise ValueError("Add a local speech model or use keyboard dictation.")
            return {"text": recognize(MODEL, y)}
        # As long as the song, whatever its meter; takes count their length in whole notes.
        total = score.total
        width = round(RATE * 15 / score.bpm * total)
        ref = score.parts[index].notes if 0 <= index < len(score.parts) else None
        if mode == "match" and not ref:
            raise ValueError("Select a part with notes to match its rhythm.")
        if action == "import":
            active = np.flatnonzero(abs(y) > 0.08 * np.max(abs(y)))
            if len(active):
                y = y[max(0, active[0] - int(0.015 * RATE)) :]
        result = []
        for i in range(loops):
            chunk = y[i * width : (i + 1) * width]
            if len(chunk) < 0.1 * RATE:
                break
            chunk = np.pad(chunk, (0, width - len(chunk)))
            if np.max(abs(chunk)) < 0.002:
                continue
            name = uuid4().hex
            save_wav(HOME / (name + ".wav"), chunk)
            text = "" if mode == "match" else words_in(chunk)
            notes = draft(
                chunk, score.bpm, ref if mode == "match" else None, total / BAR, text, ALIGNER
            )
            if any(n.word for n in notes):
                text = " ".join(n.word for n in notes if n.word)
            item = {
                "song": song,
                "bars": q(total / BAR),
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
    song: str = FIRST,
):
    if not 1 <= bars <= 8:
        raise HTTPException(400, "Choose 1–8 loops.")
    folder(song)
    return await run_in_threadpool(analyze, await body(request), action, mode, bars, index, song)


async def body(request):
    data = bytearray()
    async for block in request.stream():
        data.extend(block)
        if len(data) > 150_000_000:
            raise HTTPException(413, "Use a recording smaller than 150 MB.")
    return bytes(data)


def drafted(title, whole, text, bpm=None, pickup=0):
    """A score from a free recording: its melody on a grid, its words, and the recording itself as the voice."""
    notes = sung(whole, text, ALIGNER)
    if not notes:
        # Speech, a rhythm or a chord: the recording still becomes a song, its notes to be written.
        bars = min(BARS_MAX, max(1, -(-len(whole) // round(RATE * 2.4))))
        bpm, downbeat, placed = bpm or 100, 0.0, []
    else:
        bpm, downbeat, bars, placed = on_grid(notes, bpm, pickup, comes_round(whole), evenly(whole))
        # The recording may ring on after its last note.
        bars = min(BARS_MAX, max(bars, int((len(whole) / RATE - downbeat) / (240 / bpm))))
    name = uuid4().hex + ".wav"
    save_wav(HOME / name, from_downbeat(whole, downbeat, bars * 240 / bpm))
    part = Part(name="Melody", clips=[Clip(audio=name, bars=bars)], notes=placed)
    return Score(title=title, bpm=bpm, bars=bars, parts=[part])


def take_in(data, name, recorded):
    """A recording from anywhere becomes a song, and so does a score. The same file again is the same song."""
    song = sha256(data).hexdigest()[:12]
    if (HOME / "songs" / song / "score.json").is_file():
        return row(song) | {"known": True}
    kind = Path(name).suffix.lower()
    if kind in (".mid", ".midi", ".musicxml", ".mxl", ".xml"):
        score = (from_midi if kind.startswith(".mid") else from_musicxml)(data, clean_title(name))
        render(score)
        make(score, Meta(made=time.time(), source=name[:200], recorded=recorded), song)
        return row(song) | {"known": False}
    with guard:
        whole = decode(data)
        if len(whole) < 0.2 * RATE or np.max(abs(whole)) < 0.002:
            raise ValueError("There is no sound in this recording.")
        text = words_in(whole)
        title = clean_title(name)
        score = drafted(title, whole, text)
        audio = uuid4().hex + ".wav"
        save_wav(HOME / audio, whole)
        about = Meta(
            made=time.time(),
            source=name[:200],
            recorded=recorded,
            audio=audio,
            seconds=round(len(whole) / RATE, 1),
            heard=text[:4000],
        )
        make(score, about, song)
        # The recording exactly as it came, whatever we make of it.
        (HOME / "songs" / song / ("source" + (Path(name).suffix.lower() or ".audio"))).write_bytes(data)
        return row(song) | {"known": False}


def clean_title(name):
    stem = re.sub(r"[\x00-\x1f]", " ", Path(name).stem).strip()
    # Voice Memos names its files 20260114 093012-6F0A41B2.
    stamp = re.fullmatch(r"(\d{4})(\d\d)(\d\d) (\d\d)(\d\d)\d\d(-\w+)?", stem)
    if stamp:
        year, month, day, hour, minute, _ = stamp.groups()
        return f"Memo {year}-{month}-{day} {hour}:{minute}"
    return stem[:96] or "Untitled"


def recorded_title(path):
    """The name given to a recording in Voice Memos, which it keeps inside the file; else the file's."""
    try:
        probe = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "format_tags=title", "-of", "json", str(path)],
            capture_output=True,
            timeout=10,
            check=False,
        )
        title = (
            json.loads(probe.stdout or b"{}").get("format", {}).get("tags", {}).get("title", "").strip()
        )
    except (OSError, subprocess.TimeoutExpired, ValueError):
        title = ""
    return title + path.suffix if title and "/" not in title else path.name


@app.post("/api/import")
async def import_recording(request: Request, name: str = "Untitled.m4a", recorded: float | None = None):
    return await run_in_threadpool(take_in, await body(request), Path(name).name, recorded)


def waiting():
    """The recordings in the inbox and in Voice Memos, and whether each folder can be read."""
    done = {}
    if (HOME / "imported.json").is_file():
        done = json.loads((HOME / "imported.json").read_text())
    places, files = {}, {}
    for place, where in [("inbox", INBOX), ("voice_memos", VOICE_MEMOS)]:
        try:
            found = [p for p in where.iterdir() if p.suffix.lower() in SOUNDS and p.is_file()]
            places[place] = "ready"
        except FileNotFoundError:
            found, places[place] = [], "missing"
        except PermissionError:
            found, places[place] = [], "blocked"
        for p in found:
            stat = p.stat()
            key = sha256(f"{p}:{stat.st_size}:{stat.st_mtime_ns}".encode()).hexdigest()[:16]
            files[key] = (p, place, stat)
    return places, files, done


@app.get("/api/waiting")
async def list_waiting():
    places, files, done = await run_in_threadpool(waiting)
    items = [
        {
            "id": key,
            "name": path.name,
            "place": place,
            "recorded": getattr(stat, "st_birthtime", stat.st_mtime),
            "bytes": stat.st_size,
        }
        for key, (path, place, stat) in files.items()
        if key not in done
    ]
    items.sort(key=lambda item: item["recorded"], reverse=True)
    return {"inbox": str(INBOX), "places": places, "waiting": items}


imports = threading.Lock()


def take_waiting(ident):
    _, files, _ = waiting()
    if ident not in files:
        raise HTTPException(404, "That recording is no longer there.")
    path, _, stat = files[ident]
    # The file is read, never moved or changed.
    result = take_in(
        path.read_bytes(), recorded_title(path), getattr(stat, "st_birthtime", stat.st_mtime)
    )
    with imports:
        done = waiting()[2]
        write(HOME / "imported.json", {**done, ident: result["song"]})
    return result


@app.post("/api/waiting/{ident}/import")
async def import_waiting(ident: str):
    return await run_in_threadpool(take_waiting, ident)


class Again(BaseModel):
    revision: str
    bpm: float | None = PydanticField(default=None, ge=45, le=200)
    pickup: int = PydanticField(default=0, ge=0, lt=16)


def redraft(song, data):
    """Drafts an imported melody again at the tempo its singer says it has. Other voices stay as they are."""
    with guard:
        current, prior = read(song)
        if data.revision != current:
            raise HTTPException(
                409, "Score changed in another window. Reload to see the latest version."
            )
        about = meta(song)
        if not about.audio or not (HOME / about.audio).is_file():
            raise HTTPException(422, "This song wasn't drafted from a recording.")
        whole = decode((HOME / about.audio).read_bytes())
        text = words_in(whole)
        fresh = drafted(prior.title, whole, text, data.bpm, data.pickup)
        at = next((i for i, p in enumerate(prior.parts) if p.clips), None)
        parts = list(prior.parts)
        if at is None:
            parts.insert(0, fresh.parts[0])
        else:
            old = parts[at]
            parts[at] = fresh.parts[0].model_copy(update={"name": old.name, "clef": old.clef})
        score = Score(
            title=prior.title,
            bpm=fresh.bpm,
            bars=max(prior.bars, fresh.bars) if len(parts) > 1 else fresh.bars,
            sections=[s for s in prior.sections if s.bar < fresh.bars],
            parts=[p.model_dump() for p in parts],
        )
        render(score)
        # Listening took a moment: somebody may have edited the song meanwhile.
        if read(song)[0] != current:
            raise HTTPException(
                409, "Score changed in another window. Reload to see the latest version."
            )
        save(song, score, prior)
        write(folder(song) / "meta.json", about.model_copy(update={"heard": text[:4000]}).model_dump())
    return info(song)


@app.post("/api/songs/{song}/redraft")
async def draft_again(song: str, data: Again):
    folder(song)
    return await run_in_threadpool(redraft, song, data)


def heard_in(path):
    """A recording's times, pitches and how sure each is, for whoever looks for a tune in it."""
    times, pitch, sure, _ = track(for_models(decode(path.read_bytes())))
    return times, pitch, sure


def homes():
    return [HOME, *(p.parent for p in (HOME / "songs").glob("*/score.json"))]


flash = Flash(os.getenv("EARWORMS_FLASH_URL", "http://127.0.0.1:23765"), HOME / "flash-started")
full_songs = Shelf(homes, heard_in, flash)


@app.get("/api/songs/{song}/full")
def full(song: str):
    """The full songs made of a song, and how far those being made are."""
    return full_songs.state(folder(song))


@app.post("/api/songs/{song}/full")
def order_full(song: str, data: Order):
    if not full_songs.model.program:
        raise HTTPException(409, "ACE Music Flash isn’t installed. Earworms’ README says how.")
    made = full_songs.order(folder(song), read(song)[1], data.options)
    return {"made": [o.id for o in made], **full_songs.state(folder(song))}


def option_of(song, ident):
    try:
        return full_songs.get(folder(song), ident)
    except KeyError as e:
        raise HTTPException(404, f"There is no option {ident[:8]}.") from e


@app.get("/api/songs/{song}/full/{ident}/{name}.mp3")
def full_audio(song: str, ident: str, name: str):
    """`name` is what a saved copy is called."""
    path = folder(song) / "full" / f"{option_of(song, ident).id}.mp3"
    if not path.is_file():
        raise HTTPException(404)
    return FileResponse(path, media_type="audio/mpeg")


class Heard(BaseModel):
    rating: Rating | None = None
    note: str = PydanticField(default="", max_length=2000)


@app.put("/api/songs/{song}/full/{ident}")
def full_heard(song: str, ident: str, heard: Heard):
    option_of(song, ident)
    full_songs.change(folder(song), ident, **heard.model_dump(exclude_unset=True))
    return full_songs.state(folder(song))


@app.delete("/api/songs/{song}/full/{ident}")
def remove_full(song: str, ident: str):
    option_of(song, ident)
    full_songs.remove(folder(song), ident)
    return full_songs.state(folder(song))


@app.post("/api/songs/{song}/full/{ident}/{act}")
def full_act(song: str, ident: str, act: Literal["stop", "again"]):
    option_of(song, ident)
    getattr(full_songs, act)(folder(song), ident)
    return full_songs.state(folder(song))


class Staff(BaseModel):
    title: Label = ""


@app.post("/api/songs/{song}/full-staff/{ident}")
def full_staff(song: str, ident: str, data: Staff):
    """An option's notes, words, chords and form on a staff, as a version of the song."""
    option, (_, home) = option_of(song, ident), read(song)
    score = staff(option, data.title or f"{home.title} ({option.id})")
    render(score)
    about = Meta(made=time.time(), version_of=meta(song).version_of or song)
    return row(make(score, about))


CHECK_NOTE = HOME / "sound-check.wav"


@app.post("/api/sound-check/play")
def sound_check_play():
    """A note by the Mac itself, past the browser: whether a delay is the browser's or the speakers'."""
    if not CHECK_NOTE.is_file():
        t = np.arange(round(0.4 * RATE)) / RATE
        save_wav(CHECK_NOTE, 0.5 * np.sin(2 * np.pi * 440 * t) * np.exp(-6 * t))
    try:
        subprocess.Popen(
            ["afplay", str(CHECK_NOTE)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
        )
    except OSError as e:
        raise HTTPException(501, "This computer has no afplay.") from e
    return {}


@app.post("/api/sound-check")
async def sound_check(request: Request):
    """What a person heard on the sound check page, kept beside the songs for whoever looks into it."""
    data = bytearray()
    async for block in request.stream():
        data.extend(block)
        if len(data) > 20_000:
            raise HTTPException(413)
    try:
        write(HOME / "sound-check.json", {"at": time.time(), **json.loads(bytes(data))})
    except (ValueError, TypeError) as e:
        raise HTTPException(422) from e
    return {}


app.mount("/", StaticFiles(directory=ROOT / "web", html=True))
if __name__ == "__main__":
    import uvicorn

    INBOX.mkdir(parents=True, exist_ok=True)
    if full_songs.pending() or flash.mark.exists():
        full_songs.start()
    uvicorn.run(app, host="127.0.0.1", port=PORT, access_log=False)
