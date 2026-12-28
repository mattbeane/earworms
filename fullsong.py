"""
Full songs: a song's own notes and whatever was written around them, sung and played by a model on this computer.

An option (A, B, C…) is a form of parts: the song's own bars as they stand, a part of an earlier option, or new notes and words.
It goes to ACE Music Flash as a score of two voices, what is sung and what an instrument answers, in the ABC notation the model
was trained on. Parts are kept as notes, so the bridge of one option goes into another whatever its key and tempo are.
"""

import json
import logging
import os
import re
import shutil
import subprocess
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Annotated, Literal
from uuid import uuid4

import numpy as np
from pydantic import BaseModel, Field

from notation import BAR, BARS_MAX, Key, Meter, Note, Part, Score, Section, Text

log = logging.getLogger("uvicorn.error")

# ---- Pitches, keys and chords

STEPS = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}
SHARP = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]
FLAT = ["C", "Db", "D", "Eb", "E", "F", "Gb", "G", "Ab", "A", "Bb", "B"]
MAJOR = {
    k: i
    for i, k in enumerate(
        ["Cb", "Gb", "Db", "Ab", "Eb", "Bb", "F", "C", "G", "D", "A", "E", "B", "F#", "C#"], -7
    )
}
MINOR = {
    k: i
    for i, k in enumerate(
        ["Ab", "Eb", "Bb", "F", "C", "G", "D", "A", "E", "B", "F#", "C#", "G#", "D#", "A#"], -7
    )
}
CHORD = re.compile(r"([A-G])([#b]?)([^\s\"|:/]{0,12})(?:/([A-G])([#b]?))?")
PITCH = re.compile(r"([A-G])([#b]?)(\d)")
ACCIDENTAL = {"": 0, "#": 1, "b": -1}


def tonic(key):
    return (STEPS[key[0]] + ACCIDENTAL[key[1:].rstrip("m")]) % 12


def fifths(key):
    """A key's sharps, or its flats below zero."""
    return MINOR[key[:-1]] if key.endswith("m") else MAJOR[key]


def names(key):
    return FLAT if fifths(key) < 0 else SHARP


def midi(name):
    found = PITCH.fullmatch(name)
    if not found:
        raise ValueError(f"“{name}” is no pitch: write one like F#4 or Bb3.")
    step, sign, octave = found.groups()
    return STEPS[step] + ACCIDENTAL[sign] + 12 * (int(octave) + 1)


def moved(chord, by, spelled):
    """A chord's name, `by` semitones up."""
    root, sign, kind, bass, bass_sign = CHORD.fullmatch(chord).groups()
    name = spelled[(STEPS[root] + ACCIDENTAL[sign] + by) % 12] + kind
    return name + "/" + spelled[(STEPS[bass] + ACCIDENTAL[bass_sign] + by) % 12] if bass else name


# ---- What someone writes

KeyName = Annotated[str, Field(pattern=r"^[A-G][#b]?m?$", description="Such as F#m or Bb")]


class Own(BaseModel):
    """Bars of the song itself, note for note."""

    from_bar: int = Field(ge=1, le=BARS_MAX)
    # The voice that is sung, and one an instrument answers with; 0: none.
    voice: int = Field(ge=0, le=12, default=1)
    answer: int = Field(ge=0, le=12, default=0)
    # How many times over.
    times: int = Field(ge=1, le=16, default=1)


class Written(BaseModel):
    """One part of the form as it is asked for."""

    name: str = Field(min_length=1, max_length=40, pattern=r"^[^\x00-\x1f%\[\]]+$")
    bars: int | None = Field(ge=1, le=64, default=None)
    song: Own | None = None
    # A part of an earlier option, by its letter and its place there: "C5".
    use: str | None = Field(pattern=r"^[A-Z]{1,2}[1-9][0-9]?$", default=None)
    sing: str = Field(max_length=8000, default="")
    answer: str = Field(max_length=8000, default="")
    chords: str = Field(max_length=2000, default="")
    # The lyrics as they are to be sung, where the notes' own syllables don't spell them.
    words: str = Field(max_length=2000, default="")


class Ask(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    style: str = Field(min_length=1, max_length=1500)
    key: KeyName
    bpm: float = Field(ge=45, le=200)
    parts: list[Written] = Field(min_length=1, max_length=40)


class Order(BaseModel):
    options: list[Ask] = Field(min_length=1, max_length=6)


# ---- What it comes to


class Sung(BaseModel):
    start: int
    length: int
    pitch: int
    # A syllable that goes on ends in a hyphen; "" holds the last one. `ends`: a line of the lyrics ends with it.
    word: str = ""
    ends: bool = False


class Piece(BaseModel):
    """A part of an option's form, its times in sixteenths from its own start."""

    name: str
    bars: int
    key: str
    sung: list[Sung] = []
    answer: list[Sung] = []
    chords: list[tuple[int, str]] = []
    # Where its notes come from: "song", an earlier option's part ("C5"), or "" where they were written for it.
    source: str = ""
    own: bool = False
    # Its lyrics, where the syllables don't spell them.
    text: str = ""

    def words(self):
        if self.text:
            return self.text
        out = ""
        for n in self.sung:
            if n.word:
                out += n.word[:-1] if n.word.endswith("-") and len(n.word) > 1 else n.word + " "
            if n.ends:
                out = out.rstrip() + "\n"
        return "\n".join(line.strip() for line in out.strip().split("\n"))

    def into(self, key):
        """The same in another key, by the shorter way."""
        by = (tonic(key) - tonic(self.key) + 5) % 12 - 5
        if not by and key == self.key:
            return self
        spelled = names(key)
        return self.model_copy(
            update={
                "key": key,
                "sung": [n.model_copy(update={"pitch": n.pitch + by}) for n in self.sung],
                "answer": [n.model_copy(update={"pitch": n.pitch + by}) for n in self.answer],
                "chords": [(at, moved(name, by, spelled)) for at, name in self.chords],
            }
        )


Rating = Literal["share", "fine", "no"]


class Option(BaseModel):
    id: str
    name: str
    style: str
    key: str
    bpm: float
    beats: int = 4
    unit: int = 4
    pieces: list[Piece]
    made: float
    status: Literal["waiting", "making", "ready", "failed", "stopped"] = "waiting"
    progress: float = 0
    error: str = ""
    seed: int = 7
    tries: int = 0
    session: str | None = None
    took: float = 0
    # How much of the song's own notes was sung as written, in hundredths, and what would be by chance.
    kept: int | None = None
    chance: int | None = None
    rating: Rating | None = None
    note: str = ""

    @property
    def bar(self):
        return BAR * self.beats // self.unit

    @property
    def seconds(self):
        return sum(p.bars for p in self.pieces) * self.bar * 15 / self.bpm

    def starts(self):
        """The second each part starts at."""
        at, out = 0, []
        for p in self.pieces:
            out.append(round(at * self.bar * 15 / self.bpm, 2))
            at += p.bars
        return out

    def shown(self):
        return {
            **self.model_dump(exclude={"pieces", "session", "seed", "tries"}),
            "seconds": round(self.seconds, 1),
            "parts": [
                {
                    "part": f"{self.id}{i + 1}",
                    "name": p.name,
                    "bars": p.bars,
                    "at": at,
                    "source": p.source,
                    "own": p.own or p.source == "song",
                    "words": p.words(),
                    "chords": bars_of(p, self.bar),
                }
                for i, (p, at) in enumerate(zip(self.pieces, self.starts(), strict=True))
            ],
        }


def bars_of(piece, bar):
    """Its chords as someone would write them."""
    return " | ".join(
        " ".join(
            name if at % bar == 0 else f"{name}:{at % bar}"
            for at, name in piece.chords
            if i * bar <= at < (i + 1) * bar
        )
        for i in range(piece.bars)
    ).strip(" |")


def line(text, where, words=True):
    """`They@C#4:2 z:2 moun-@F#4:2 tain@E4:2`, with `~@D4:2` to hold a syllable on and `/` at the end of a line of words."""
    notes, at = [], 0
    for token in text.split():
        if token == "/":
            if notes:
                notes[-1].ends = True
            continue
        if token == "|":
            continue
        what, colon, length = token.rpartition(":")
        if not colon or not length.isdigit() or not 1 <= int(length) <= 256:
            raise ValueError(f"{where}: “{token}” needs a length in sixteenths, like F#4:2.")
        if what != "z":
            word, _, name = what.rpartition("@")
            pitch = midi(name)
            if not 36 <= pitch <= 88:
                raise ValueError(f"{where}: {name} is out of a voice's reach.")
            notes.append(
                Sung(
                    start=at,
                    length=int(length),
                    pitch=pitch,
                    word="" if word == "~" or not words else word,
                )
            )
        at += int(length)
    return notes, at


def harmony(text, bars, bar, where):
    """`F#m7 | Bm7 Dmaj7:8 C#7:12`: a bar's chords share it evenly unless each later one says where it starts. Fewer bars go round."""
    if not text.strip():
        return []
    given = [b.split() for b in text.strip().strip("|").split("|")]
    if len(given) > bars:
        raise ValueError(f"{where}: {len(given)} bars of chords for {bars} bars.")
    out = []
    for i in range(bars):
        here = given[i % len(given)]
        for j, token in enumerate(here):
            name, colon, at = token.partition(":")
            if not CHORD.fullmatch(name):
                raise ValueError(f"{where}: “{name}” is no chord symbol.")
            at = int(at) if colon and at.isdigit() else j * bar // len(here)
            if at >= bar or out and i * bar + at <= out[-1][0]:
                raise ValueError(f"{where}: the chords of bar {i + 1} are out of order.")
            out.append((i * bar + at, name))
    return out


def own_notes(score, voice, first, last):
    """A voice's notes between two times as the format holds them: whole sixteenths, one at a time."""
    if voice > len(score.parts):
        raise ValueError(f"The song has no voice {voice}.")
    out = []
    for n in score.parts[voice - 1].notes:
        if not first <= n.start < last:
            continue
        start, end = round(n.start - first), round(min(n.start + n.length, last) - first)
        if out and start < out[-1].start + out[-1].length:
            start = out[-1].start + out[-1].length
        if end > start:
            out.append(Sung(start=start, length=end - start, pitch=n.pitch, word=n.word))
    return out


def own_piece(score, own, bars, bar, name, key):
    starts = score.starts()
    if own.from_bar - 1 + bars > score.bars:
        raise ValueError(f"{name}: the song has {score.bars} bars.")
    first, last = starts[own.from_bar - 1], starts[own.from_bar - 1 + bars]
    if last - first != bars * bar:
        raise ValueError(f"{name}: those bars change meter or have a pickup, which a full song can't.")
    sung = own_notes(score, own.voice, first, last) if own.voice else []
    answer = own_notes(score, own.answer, first, last) if own.answer else []
    spoken = [n for n in sung if n.word]
    if spoken:
        # What follows the last word's bar without words is no lyric: an instrument takes it.
        after = (spoken[-1].start // bar + 1) * bar
        if not answer:
            answer = [n for n in sung if n.start >= after]
        sung = [n for n in sung if n.start < after]
        for n, following in zip(sung, [*sung[1:], None], strict=True):
            n.ends = following is None or following.start - n.start - n.length >= 6
    # People hum low. A model sings best about A3.
    if sung:
        # The whole voice decides, so that each stretch of it moves alike.
        middle = float(np.median([n.pitch for n in score.parts[own.voice - 1].notes]))
        up = 12 * round((57 - middle) / 12)
        for n in [*sung, *answer]:
            n.pitch += up
    chords = [
        (round(c.at - first), c.text)
        for c in score.chords
        if first <= c.at < last and CHORD.fullmatch(c.text)
    ]
    return repeated(
        Piece(
            name=name,
            bars=bars,
            key=key,
            sung=sung,
            answer=answer,
            chords=chords,
            source="song",
            own=True,
        ),
        own.times,
        bar,
    )


def repeated(piece, times, bar):
    if times == 1:
        return piece
    by = piece.bars * bar
    many = {
        voice: [
            n.model_copy(update={"start": n.start + i * by})
            for i in range(times)
            for n in getattr(piece, voice)
        ]
        for voice in ("sung", "answer")
    }
    chords = [(at + i * by, name) for i in range(times) for at, name in piece.chords]
    return piece.model_copy(update={**many, "bars": piece.bars * times, "chords": chords})


def compose(ask, score, known, ident):
    """An option as asked for, over the song as it is now and the options there are."""
    if (ask.key.removesuffix("m")) not in (MINOR if ask.key.endswith("m") else MAJOR):
        raise ValueError(f"{ask.name}: there is no key of {ask.key}.")
    beats, unit = score.meter(0)
    bar = BAR * beats // unit
    pieces = []
    for i, w in enumerate(ask.parts):
        where = f"{ask.name}, part {i + 1} ({w.name})"
        if w.use:
            letter, number = re.fullmatch(r"([A-Z]+)(\d+)", w.use).groups()
            found = known.get(letter)
            if not found or int(number) > len(found.pieces):
                raise ValueError(f"{where}: there is no part {w.use}.")
            if (found.beats, found.unit) != (beats, unit):
                raise ValueError(f"{where}: {w.use} is in another meter.")
            piece = (
                found.pieces[int(number) - 1]
                .into(ask.key)
                .model_copy(update={"name": w.name, "source": w.use})
            )
        elif w.song:
            bars = w.bars or score.bars - w.song.from_bar + 1
            piece = own_piece(score, w.song, bars, bar, w.name, ask.key)
        else:
            if not w.bars:
                raise ValueError(f"{where}: say how many bars it has.")
            piece = Piece(name=w.name, bars=w.bars, key=ask.key)
        for voice, text in (("sung", w.sing), ("answer", w.answer)):
            if text.strip():
                notes, length = line(text, where, words=voice == "sung")
                if length > piece.bars * bar:
                    raise ValueError(f"{where}: {length / bar:g} bars of notes for {piece.bars} bars.")
                # Its own words or tune now, whatever the rest of it was.
                change = {voice: notes, **({"own": False, "text": ""} if voice == "sung" else {})}
                piece = piece.model_copy(update=change)
        if w.words.strip():
            said = "\n".join(x.strip() for x in w.words.replace("/", "\n").split("\n") if x.strip())
            piece = piece.model_copy(update={"text": said})
        if w.chords.strip():
            piece = piece.model_copy(update={"chords": harmony(w.chords, piece.bars, bar, where)})
        if not (piece.sung or piece.answer or piece.chords):
            raise ValueError(f"{where}: it has no notes and no chords.")
        pieces.append(piece)
    option = Option(
        id=ident,
        name=ask.name,
        style=ask.style,
        key=ask.key,
        bpm=ask.bpm,
        beats=beats,
        unit=unit,
        pieces=pieces,
        made=time.time(),
    )
    if not 10 <= option.seconds <= 360:
        raise ValueError(
            f"{ask.name} is {option.seconds:.0f} seconds long. A full song is 10 seconds to 6 minutes."
        )
    return option


# ---- The score a model reads

LENGTHS = [16, 12, 8, 6, 4, 3, 2, 1]


def voice(notes, bars, bar, key, chords=()):
    """A voice's bars. A note is split and tied where a bar or a chord begins inside it."""
    chords = dict(chords)
    cuts = sorted({*range(0, (bars + 1) * bar, bar), *chords})
    signature = {step: 0 for step in "CDEFGAB"}
    count = fifths(key)
    signature |= {s: 1 for s in "FCGDAEB"[: max(0, count)]} | {
        s: -1 for s in "BEADGCF"[: max(0, -count)]
    }
    spelled = names(key)
    pieces, at = [], 0
    for n in notes:
        pieces += [(at, n.start, None), (n.start, n.start + n.length, n.pitch)]
        at = n.start + n.length
    pieces.append((at, bars * bar, None))
    out, now = [], {}
    for a, b, pitch in pieces:
        while a < b:
            if a % bar == 0:
                now = {}
            end = min([b, *[c for c in cuts if c > a]])
            length = next(n for n in LENGTHS if n <= end - a)
            token = f'"{chords[a]}"' if a in chords else ""
            if pitch is None:
                token += "z"
            else:
                name, octave = spelled[pitch % 12], pitch // 12 - 1
                step, alter = name[0], ACCIDENTAL[name[1:]]
                if now.get((step, octave), signature[step]) != alter:
                    token += {1: "^", 0: "=", -1: "_"}[alter]
                    now[step, octave] = alter
                token += step + "," * (4 - octave) if octave <= 4 else step.lower() + "'" * (octave - 5)
            a += length
            out.append(
                token
                + (str(length) if length > 1 else "")
                + ("-" if pitch is not None and a < b else "")
            )
            if a % bar == 0:
                out.append("|\n" if a == bars * bar else "|")
    return "".join(out)


def abc(option):
    bar = option.bar
    head = ["X:1", "T:", f"M:{option.beats}/{option.unit}", "L:1/16", f"Q:1/4={round(option.bpm)}"]
    head += [
        'V: Vocal clef=treble name="Vocal Melody" snm="Vocal"',
        'V: Ins clef=treble name="Ins Melody" snm="Inst."',
    ]
    body = [*head, f"K:{option.key}"]
    for p in option.pieces:
        body.append("% " + p.name.lower())
        # Four bars of one voice, then of the other: a note held over into the next four starts there again.
        for first in range(0, p.bars, 4):
            n = min(4, p.bars - first)
            lo, hi = first * bar, (first + n) * bar

            def cut(notes, lo=lo, hi=hi):
                return [
                    m.model_copy(
                        update={
                            "start": max(m.start, lo) - lo,
                            "length": min(m.start + m.length, hi) - max(m.start, lo),
                        }
                    )
                    for m in notes
                    if m.start < hi and m.start + m.length > lo
                ]

            chords = [(at - lo, name) for at, name in p.chords if lo <= at < hi]
            body.append("V: Vocal\n" + voice(cut(p.sung), n, bar, option.key, chords).rstrip("\n"))
            body.append("V: Ins\n" + voice(cut(p.answer), n, bar, option.key).rstrip("\n"))
    return "\n".join(body) + "\n"


def lyrics(option):
    return "\n\n".join(f"[{p.name}]\n{p.words()}" for p in option.pieces if p.words())


def caption(option):
    key = option.key[:-1] + " minor" if option.key.endswith("m") else option.key + " major"
    return f"{option.style.strip().rstrip('.')}, {round(option.bpm)} BPM, {key}"


def staff(option, title):
    """An option's score as a song: what is sung, what answers, its form and its chords."""
    bars = sum(p.bars for p in option.pieces)
    if bars > BARS_MAX:
        raise ValueError(f"That option has {bars} bars, and a song holds {BARS_MAX}.")
    sections, chords, voices, first = [], [], {"sung": [], "answer": []}, 0
    for p in option.pieces:
        at = first * option.bar
        sections.append(Section(name=p.name, bar=first))
        chords += [Text(at=at + a, text=name) for a, name in p.chords]
        for kind, notes in voices.items():
            notes += [
                Note(start=at + n.start, length=n.length, pitch=n.pitch, word=n.word)
                for n in getattr(p, kind)
            ]
        first += p.bars
    parts = [Part(name="Voice", notes=voices["sung"])]
    if voices["answer"]:
        parts.append(Part(name="Answer", notes=voices["answer"], sound="guitar"))
    return Score(
        title=title[:96],
        bpm=option.bpm,
        bars=bars,
        sections=sections,
        chords=chords,
        parts=parts,
        keys=[Key(bar=0, fifths=fifths(option.key), minor=option.key.endswith("m"))],
        meters=[]
        if (option.beats, option.unit) == (4, 4)
        else [Meter(bar=0, beats=option.beats, unit=option.unit)],
    )


# ---- Whether the tune is still in it


def kept(option, times, pitch, sure):
    """
    How much of the song's own tune was sung, and how much a tune of the same notes in another order would seem to be, in
    hundredths. The octave doesn't count. Each part is looked for a few seconds around its place. It reads the whole mix, and
    tells a tune that was lost from one that wasn't, not a good song from a bad one.
    """
    step = 15 / option.bpm
    shuffle = np.random.default_rng(1)
    clear = sure > 0.5

    def best(notes, at):
        found = 0
        for off in np.arange(-30 * step, 30 * step, 0.03):
            hit = 0
            for n in notes:
                a = at + off + n.start * step
                lo, hi = np.searchsorted(times, [a + 0.2 * n.length * step, a + 0.85 * n.length * step])
                heard = pitch[lo:hi][clear[lo:hi]]
                hit += len(heard) >= 2 and abs((np.median(heard) - n.pitch + 6) % 12 - 6) < 0.8
            found = max(found, hit / len(notes))
        return found

    real, chance = [], []
    for p, at in zip(option.pieces, option.starts(), strict=True):
        if not p.own or len(p.sung) < 4 or len(real) == 4:
            continue
        real.append(best(p.sung, at))
        mixed = shuffle.permutation([n.pitch for n in p.sung])
        chance.append(
            best(
                [n.model_copy(update={"pitch": int(m)}) for n, m in zip(p.sung, mixed, strict=True)], at
            )
        )
    if not real:
        return None, None
    return round(100 * float(np.mean(real))), round(100 * float(np.mean(chance)))


# ---- The model


class Refused(Exception):
    pass


class Flash:
    """ACE Music Flash: a program of its own on this computer, with a service that keeps its models loaded."""

    def __init__(self, url="http://127.0.0.1:23765", mark=None):
        """`mark`: a file that says it was started here, for an Earworms that starts again meanwhile."""
        self.url = url
        self.mark = mark

    @property
    def program(self):
        at = (
            os.getenv("EARWORMS_FLASH")
            or shutil.which("acemusic")
            or str(Path.home() / ".local/bin/acemusic")
        )
        return at if Path(at).is_file() else None

    def ask(self, path, body=None, timeout=60):
        data = None if body is None else json.dumps(body).encode()
        request = urllib.request.Request(self.url + path, data, {"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(request, timeout=timeout) as answer:
                return json.load(answer)
        except urllib.error.HTTPError as e:
            raise Refused(e.read().decode(errors="replace")[:300]) from e

    def wake(self):
        """Loads the models, which takes about two minutes, unless they are."""
        try:
            if self.ask("/api/info", timeout=5)["readiness"] == "ready":
                return
        except (OSError, Refused):
            pass
        if self.mark:
            self.mark.touch()
        done = subprocess.run(
            [self.program, "service", "start"],
            check=False,
            capture_output=True,
            text=True,
            timeout=1800,
        )
        if done.returncode:
            raise Refused(
                (done.stderr or done.stdout).strip()[-300:] or "ACE Music Flash didn't start."
            )

    def begin(self, option):
        body = {"caption": caption(option), "lyrics": lyrics(option), "score": abc(option)}
        return self.ask(
            "/api/sessions", {**body, "duration": round(option.seconds), "seed": option.seed}
        )["id"]

    def follow(self, session, since):
        return self.ask(f"/api/sessions/{session}/events?since={since}")

    def fetch(self, session, path):
        part = path.with_suffix(".part")
        with (
            urllib.request.urlopen(f"{self.url}/api/sessions/{session}/mp3", timeout=300) as answer,
            part.open("wb") as file,
        ):
            shutil.copyfileobj(answer, file)
        part.replace(path)

    def stop(self, session):
        self.ask(f"/api/sessions/{session}/stop", {})

    def rest(self):
        """Gives its memory back, if it was started here."""
        if self.mark and self.mark.exists():
            self.mark.unlink()
            try:
                self.ask("/api/shutdown", {})
            except (OSError, Refused):
                log.warning("ACE Music Flash didn't stop")


class Shelf:
    """The options of the songs, one JSON file and one MP3 each in the song's `full` folder, and the thread that makes them."""

    def __init__(self, homes, listen, model=None, idle=300, pause=2):
        """`homes()`: every song's folder. `listen(path)`: a recording's times, pitches and how sure they are."""
        self.homes, self.listen, self.model = homes, listen, model or Flash()
        self.idle, self.pause = idle, pause
        self.lock = threading.RLock()
        self.wanted = threading.Event()
        self.thread = None

    # -- The files

    def all(self, home):
        found = [Option.model_validate_json(p.read_bytes()) for p in (home / "full").glob("*.json")]
        return sorted(found, key=lambda o: (len(o.id), o.id))

    def get(self, home, ident):
        path = home / "full" / f"{ident}.json"
        if not re.fullmatch(r"[A-Z]{1,2}", ident) or not path.is_file():
            raise KeyError(ident)
        return Option.model_validate_json(path.read_bytes())

    def put(self, home, option):
        path = home / "full" / f"{option.id}.json"
        path.parent.mkdir(exist_ok=True)
        tmp = path.with_suffix(f".{uuid4().hex}.tmp")
        tmp.write_text(option.model_dump_json(indent=1))
        tmp.replace(path)

    def change(self, home, ident, **update):
        """`None` when it's gone meanwhile."""
        with self.lock:
            try:
                option = self.get(home, ident).model_copy(update=update)
            except KeyError:
                return None
            self.put(home, option)
            return option

    def letter(self, home, ahead=None):
        """The next option's letter, never given twice: people remember what C was. `ahead`: only what it will be, so many later."""
        last = home / "full" / "last"
        n = (int(last.read_text()) if last.is_file() else 0) + 1 + (ahead or 0)
        if n > 700:
            raise ValueError("This song has all the options it can have.")
        if ahead is None:
            last.parent.mkdir(exist_ok=True)
            last.write_text(str(n))
        return chr(64 + n) if n <= 26 else chr(64 + (n - 1) // 26) + chr(65 + (n - 1) % 26)

    def order(self, home, score, asks):
        with self.lock:
            known = {o.id: o for o in self.all(home)}
            made = []
            for ask in asks:
                ident = self.letter(home, len(made))
                option = compose(ask, score, known, ident)
                known[ident] = option
                made.append(option)
            for option in made:
                self.letter(home)
                self.put(home, option)
        self.start()
        return made

    def again(self, home, ident):
        """Makes one that didn't work; plays one that did anew, as an option of its own: the first may be the better."""
        option = self.get(home, ident)
        if option.status in ("waiting", "making"):
            return option
        fresh = {
            "status": "waiting",
            "progress": 0,
            "error": "",
            "session": None,
            "tries": 0,
            "seed": option.seed + 1,
        }
        if option.status != "ready":
            option = self.change(home, ident, **fresh)
        else:
            with self.lock:
                heard = {
                    "rating": None,
                    "note": "",
                    "kept": None,
                    "chance": None,
                    "took": 0,
                    "made": time.time(),
                }
                name = option.name if option.name.endswith(", again") else option.name + ", again"
                option = option.model_copy(
                    update={**fresh, **heard, "id": self.letter(home), "name": name}
                )
                self.put(home, option)
        self.start()
        return option

    def stop(self, home, ident):
        option = self.get(home, ident)
        if option.status not in ("waiting", "making"):
            return option
        option = self.change(home, ident, status="stopped")
        if option.session:
            try:
                self.model.stop(option.session)
            except (OSError, Refused):
                log.warning("A full song could not be stopped")
        return option

    def remove(self, home, ident):
        self.stop(home, ident)
        with self.lock:
            for ending in ("json", "mp3"):
                (home / "full" / f"{ident}.{ending}").unlink(missing_ok=True)

    # -- The making

    def pending(self):
        found = []
        for home in self.homes():
            found += [(o.made, home, o) for o in self.all(home) if o.status in ("waiting", "making")]
        # One that was being made when Earworms closed goes on first.
        return sorted(found, key=lambda f: (f[2].status != "making", f[0], len(f[2].id), f[2].id))

    def start(self):
        with self.lock:
            self.wanted.set()
            if self.thread is None or not self.thread.is_alive():
                self.thread = threading.Thread(target=self.work, daemon=True)
                self.thread.start()

    def work(self):
        while True:
            self.wanted.clear()
            for _, home, option in self.pending()[:1]:
                self.wanted.set()
                try:
                    self.make(home, option)
                except Exception as e:
                    log.exception("A full song failed")
                    said = str(e) if isinstance(e, Refused) else "ACE Music Flash stopped answering."
                    now = self.change(home, option.id, error=said)
                    if now and now.status == "making":
                        self.change(home, option.id, status="failed")
            if self.wanted.is_set():
                continue
            if not self.wanted.wait(self.idle):
                with self.lock:
                    if not self.wanted.is_set():
                        self.model.rest()
                        self.thread = None
                        return

    def make(self, home, option):
        began = time.time()
        resumed = option.session
        option = self.change(home, option.id, status="making", tries=option.tries + (not resumed))
        if option is None:
            return
        self.model.wake()
        session = None
        if resumed:
            try:
                self.model.follow(resumed, 0)
                session = resumed
            except Refused:
                pass
        if session is None:
            if self.get(home, option.id).status != "making":
                return
            session = self.model.begin(option)
            self.change(home, option.id, session=session)
        since, reached = 0, 0
        while True:
            page = self.model.follow(session, since)
            for event in page["events"]:
                since = max(since, event["seq"])
                if event["event"] == "audio":
                    reached = event["end"] / event["sample_rate"]
                elif event["event"] == "error":
                    raise Refused(str(event.get("message"))[:300])
            now = self.change(home, option.id, progress=round(min(0.99, reached / option.seconds), 3))
            if now is None or now.status != "making":
                # Stopped or thrown away here. A stop that came while it was being ordered had nothing to stop yet.
                if page["status"] in ("created", "queued", "running"):
                    self.model.stop(session)
                return
            if page["status"] == "complete":
                break
            if page["status"] in ("failed", "stopped"):
                raise Refused("ACE Music Flash ended it early.")
            if not page["events"]:
                time.sleep(self.pause)
        path = home / "full" / f"{option.id}.mp3"
        self.model.fetch(session, path)
        try:
            real, chance = kept(option, *self.listen(path))
        except Exception:
            log.exception("A full song's tune could not be checked")
            real = chance = None
        # A tune that came out no better than chance is lost: once more, with other dice.
        if real is not None and real < chance + 8 and option.tries < 2:
            self.change(
                home, option.id, status="waiting", session=None, seed=option.seed + 1, progress=0
            )
            return
        took = round(time.time() - began)
        self.change(
            home, option.id, status="ready", progress=1, error="", kept=real, chance=chance, took=took
        )

    def state(self, home):
        """A song's options, and how long those being made still take: about 3.2 seconds for each second of music."""
        options = self.all(home)
        done = [o.took / o.seconds for o in options if o.status == "ready" and o.took]
        pace = float(np.median(done)) if len(done) > 2 else 3.2
        ahead, left = 0, {}
        for _, where, o in self.pending():
            ahead += pace * o.seconds * (1 - o.progress)
            if where == home:
                left[o.id] = round(ahead)
        return {
            "maker": "ready" if self.model.program else "missing",
            "options": [{**o.shown(), "left": left.get(o.id)} for o in options],
        }
