"""
Yolo: a full song from however little there is, by a model that reads a melody.

A song goes out as a score of two voices, what is sung and what an instrument answers, in the ABC notation that ACE Music's
models read. `Line` holds a voice in sixteenths; `abc` writes the score, `ace` and `flash` have it made.
"""

import json
import re
import shutil
import ssl
import subprocess
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

import certifi

BAR = 16
TRUST = ssl.create_default_context(cafile=certifi.where())
KEY = Path.home() / ".config/earworms/ace-key"
API = "https://api.acemusic.ai/v1/tasks"
STEPS = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}
NAMES = [
    ("C", 0),
    ("C", 1),
    ("D", 0),
    ("D", 1),
    ("E", 0),
    ("F", 0),
    ("F", 1),
    ("G", 0),
    ("G", 1),
    ("A", 0),
    ("A", 1),
    ("B", 0),
]
SHARPS = {
    "C": "",
    "Am": "",
    "G": "F",
    "Em": "F",
    "D": "FC",
    "Bm": "FC",
    "A": "FCG",
    "F#m": "FCG",
    "E": "FCGD",
    "C#m": "FCGD",
}
LENGTHS = [16, 12, 8, 6, 4, 3, 2, 1]


def pitch(name):
    """F#4 is 66."""
    step, sharp, octave = re.fullmatch(r"([A-G])(#?)(\d)", name).groups()
    return STEPS[step] + bool(sharp) + 12 * (int(octave) + 1)


def sung(text):
    """
    A line as `(start, length, pitch)` and its words, from `They@C#4:2 z:2 moun-@F#4:2 tain@E4:2`: a syllable that goes on ends in
    a hyphen, `~` holds the last one over another note, and `/` ends a line of the lyrics.
    """
    notes, words, at = [], "", 0
    for token in text.split():
        if token == "/":
            words = words.rstrip() + "\n"
            continue
        what, length = token.rsplit(":", 1)
        if what != "z":
            word, name = what.split("@")
            notes.append((at, int(length), pitch(name)))
            if word != "~":
                words += word[:-1] if word.endswith("-") else word + " "
        at += int(length)
    if at % BAR:
        raise ValueError(f"{at / BAR} bars: {text[:60]}")
    return notes, words.strip(), at // BAR


def voice(notes, bars, key, chords=()):
    """A voice's bars. `chords` are `(start, name)`; a note is split and tied where a bar or a chord begins inside it."""
    chords = dict(chords)
    cuts = sorted({*range(0, (bars + 1) * BAR, BAR), *chords})
    pieces, at = [], 0
    for start, length, midi in sorted(notes):
        if start < at:
            raise ValueError(f"two notes at once, at {start}")
        pieces += [(at, start, None), (start, start + length, midi)]
        at = start + length
    pieces.append((at, bars * BAR, None))
    out, altered = [], {}
    for a, b, midi in pieces:
        while a < b:
            end = min([b, *[c for c in cuts if c > a]])
            length = next(n for n in LENGTHS if n <= end - a)
            if a % BAR == 0:
                altered = {}
            token = f'"{chords[a]}"' if a in chords else ""
            if midi is None:
                token += "z"
            else:
                step, sharp = NAMES[midi % 12]
                octave = midi // 12 - 1
                now = altered.get((step, octave), step in SHARPS[key])
                if bool(sharp) != now:
                    token += "^" if sharp else "="
                    altered[step, octave] = bool(sharp)
                token += step + "," * (4 - octave) if octave <= 4 else step.lower() + "'" * (octave - 5)
            a += length
            out.append(
                token
                + (str(length) if length > 1 else "")
                + ("-" if midi is not None and a < b else "")
            )
            if a % BAR == 0:
                out.append("|\n" if a % (4 * BAR) == 0 or a == bars * BAR else "|")
    return "".join(out)


def abc(sections, bpm, key):
    """`sections` are `(name, bars, sung notes, answering notes, chords)`."""
    head = ["X:1", "T:", "M:4/4", "L:1/16", f"Q:1/4={round(bpm)}"]
    head += [
        'V: Vocal clef=treble name="Vocal Melody" snm="Vocal"',
        'V: Ins clef=treble name="Ins Melody" snm="Inst."',
        f"K:{key}",
    ]
    body = ""
    for name, bars, vocal, answer, chords in sections:
        body += f"% {name}\n"
        for first in range(0, bars, 4):
            n, lo = min(4, bars - first), first * BAR
            hi = lo + n * BAR

            def cut(notes, lo=lo, hi=hi):
                return [(s - lo, *rest) for s, *rest in notes if lo <= s < hi]

            body += "V: Vocal\n" + voice(cut(vocal), n, key, cut(chords))
            body += "V: Ins\n" + voice(cut(answer), n, key)
    return "\n".join(head) + "\n" + body


def _ask(url, body=None, headers=()):
    request = urllib.request.Request(
        url,
        json.dumps(body).encode() if body else None,
        {"Content-Type": "application/json", "User-Agent": "earworms", **dict(headers)},
    )
    with urllib.request.urlopen(request, timeout=120, context=TRUST) as answer:
        return json.load(answer)


def ace(out, caption, lyrics, score, seconds):
    """A song by ACE Music v1.1, at 15 cents. What was ordered is kept beside `out`, so that asking again never pays twice."""
    key = {"Authorization": "Bearer " + KEY.read_text().strip()}
    kept = out.with_suffix(".ace.json")
    order = json.loads(kept.read_text()) if kept.exists() else {"key": str(uuid.uuid4())}
    params = {"model": "acemusic1.1-preview", "caption": caption, "lyrics": lyrics, "abc": score}
    params |= {"duration_sec": max(30, round(seconds)), "formats": ["mp3", "wav"]}
    order.setdefault("body", {"capability": "song_generate", "params": params})
    kept.write_text(json.dumps(order, indent=1))
    if "task" not in order:
        order["task"] = _ask(API, order["body"], {**key, "Idempotency-Key": order["key"]})["task_id"]
        kept.write_text(json.dumps(order, indent=1))
    for _ in range(300):
        try:
            task = _ask(f"{API}/{order['task']}", headers=key)
        except urllib.error.URLError as e:
            if isinstance(e, urllib.error.HTTPError) and e.code < 500 and e.code != 429:
                raise
            task = {"status": "unknown"}
        if task["status"] in ("succeeded", "failed"):
            break
        time.sleep(5)
    kept.write_text(json.dumps({**order, "answer": task}, indent=1))
    if task["status"] != "succeeded":
        raise RuntimeError(f"ACE Music: {task.get('error') or task['status']}")
    song = task["result"]["songs"][0]
    url = song.get("audio_url") or song["url"]
    with urllib.request.urlopen(url, timeout=300, context=TRUST) as answer, out.open("wb") as file:
        shutil.copyfileobj(answer, file)
    return task


def flash(out, caption, lyrics, score, seconds, seed=7):
    """The same by ACE Music Flash on this computer."""
    words, notes = out.with_suffix(".txt"), out.with_suffix(".abc")
    words.write_text(lyrics)
    notes.write_text(score)
    program = shutil.which("acemusic") or str(Path.home() / ".local/bin/acemusic")
    command = [
        program,
        "run",
        caption,
        "--score",
        notes,
        "--lyrics-file",
        words,
        "--duration",
        str(round(seconds)),
    ]
    subprocess.run(
        [*command, "--seed", str(seed), "-o", out], check=True, capture_output=True, text=True
    )
