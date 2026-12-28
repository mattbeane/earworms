"""
A song's notation: what a score holds, its MusicXML, its MIDI and its engraving.

Times are in sixteenths from the start of the song, whole or fractions of one (a triplet eighth is 4/3): every fraction is a
multiple of 1/1260, so the same time is the same number wherever it is worked out. A part sings one note, or one chord, at a
time. Fields beyond the first version's are left out of what is saved while they say nothing.
"""

import re
import xml.etree.ElementTree as ET
from importlib.resources import files
from io import BytesIO
from typing import Annotated, Literal

import mido
import verovio
from pydantic import (
    AfterValidator,
    BaseModel,
    Field,
    StringConstraints,
    model_serializer,
    model_validator,
)

BAR = 16  # a bar of 4/4, and the whole note that recordings are measured in
BARS_MAX = 128
FINE = 1260
Label = Annotated[str, StringConstraints(max_length=96, pattern=r"^[^\x00-\x1f]*$")]


def q(x):
    """The nearest time there is; a whole one as an int."""
    n = round(x * FINE)
    return n // FINE if n % FINE == 0 else n / FINE


def whole(x):
    """The same for a stretch of a recording, counted in whole notes."""
    n = round(x * FINE * BAR)
    return n // (FINE * BAR) if n % (FINE * BAR) == 0 else n / (FINE * BAR)


Time = Annotated[int | float, AfterValidator(q)]
Whole = Annotated[int | float, AfterValidator(whole)]
Pitch = Annotated[int, Field(ge=24, le=96)]
LONGEST = 2 * BAR * BARS_MAX


class Lean(BaseModel):
    """A model that leaves out what says nothing, except the fields named in `ALWAYS`."""

    @model_serializer(mode="wrap")
    def lean(self, handler):
        always = getattr(type(self), "always", None)
        fields = type(self).model_fields
        return {
            k: v
            for k, v in handler(self).items()
            if always is None or k in always() or v != fields[k].get_default(call_default_factory=True)
        }


MARKS = [
    *["staccato", "staccatissimo", "tenuto", "accent", "marcato", "fermata", "breath"],
    *["trill", "mordent", "inverted mordent", "turn", "tremolo", "arpeggio", "slide"],
]
Mark = Literal[tuple(MARKS)]
DYNAMICS = {
    "ppp": 26,
    "pp": 38,
    "p": 52,
    "mp": 68,
    "mf": 82,
    "f": 98,
    "ff": 112,
    "fff": 124,
    "sfz": 118,
    "fp": 98,
}
Dynamic = Literal[("", *DYNAMICS)]


class Note(Lean):
    @staticmethod
    def always():
        return {"pitch", "start", "length", "word"}

    pitch: Pitch
    start: Time = Field(ge=0, lt=LONGEST)
    length: Time = Field(gt=0, le=LONGEST)
    word: Label = ""
    # The rest of a chord, and the grace notes before it.
    chord: list[Pitch] = Field(default_factory=list, max_length=9)
    grace: list[Pitch] = Field(default_factory=list, max_length=4)
    # How its black keys are written, where that differs from the key's way.
    spell: Literal["", "sharp", "flat"] = ""
    marks: list[Mark] = Field(default_factory=list, max_length=8)
    dynamic: Dynamic = ""
    # The words of the second verse and those after it.
    verses: list[Label] = Field(default_factory=list, max_length=7)
    stem: Literal["", "up", "down"] = ""


CLEFS = {
    "treble": ("G", 2),
    "alto": ("C", 3),
    "tenor": ("C", 4),
    "bass": ("F", 4),
}


class Clip(BaseModel):
    """
    A stretch of a recording: `bars` of it from `start` in the take, heard from `at` in the song, all in whole notes (bars of
    4/4, whatever the song's meter). The take itself lies `offset` sixteenths later than that says: one whose singer comes
    in on the and of one.
    """

    audio: str = Field(pattern=r"^[a-f0-9]{32}\.wav$")
    at: Whole = Field(ge=0, lt=2 * BARS_MAX, default=0)
    start: Whole = Field(ge=0, lt=2 * BARS_MAX, default=0)
    bars: Whole = Field(gt=0, le=2 * BARS_MAX, default=1)
    offset: Time = Field(gt=-LONGEST, lt=LONGEST, default=0)


class Tuplet(BaseModel):
    """`n` equal notes in the time of `m`, over `length` from `start`: a triplet of eighths on a beat is 3 in 2 over 4."""

    start: Time = Field(ge=0)
    length: Time = Field(gt=0)
    n: int = Field(ge=2, le=9)
    m: int = Field(ge=1, le=8)


class Span(BaseModel):
    """A line over the notes from `start` until `end`."""

    kind: Literal["slur", "crescendo", "diminuendo", "8va", "8vb"]
    start: Time = Field(ge=0)
    end: Time = Field(gt=0)


SOUNDS = ["tine", "piano", "organ", "strings", "guitar", "bass", "flute", "brass", "choir", "marimba"]


class Part(Lean):
    @staticmethod
    def always():
        return {"clef", "name", "clips", "notes"}

    clef: Literal["auto", "treble", "alto", "tenor", "bass"] = "auto"
    name: Label
    clips: list[Clip] = Field(default_factory=list, max_length=4 * BARS_MAX)
    notes: list[Note] = Field(max_length=BAR * BARS_MAX)
    tuplets: list[Tuplet] = Field(default_factory=list, max_length=1024)
    spans: list[Span] = Field(default_factory=list, max_length=1024)
    sound: Literal[tuple(SOUNDS)] = "tine"
    volume: float = Field(default=1, ge=0, le=2)
    pan: float = Field(default=0, ge=-1, le=1)

    @model_validator(mode="before")
    @classmethod
    def one_bar_take(cls, data):
        """Scores saved while a song was one bar long name their take as `audio`."""
        if isinstance(data, dict) and data.get("audio") and not data.get("clips"):
            data = {**data, "clips": [{"audio": data["audio"]}]}
        return data

    def display_clef(self):
        if self.clef != "auto":
            return self.clef
        return (
            "bass"
            if not self.notes or sum(n.pitch for n in self.notes) < 58 * len(self.notes)
            else "treble"
        )

    @model_validator(mode="after")
    def check(self):
        end = 0
        for n in self.notes:
            if n.start < end:
                raise ValueError("Each voice sings one note at a time.")
            end = q(n.start + n.length)
        end = 0
        for t in self.tuplets:
            if t.start < end:
                raise ValueError("Tuplets follow each other: one can't lie in another.")
            end = q(t.start + t.length)
        if any(s.end <= s.start for s in self.spans):
            raise ValueError("A line ends after it starts.")
        return self


Bar = Annotated[int, Field(ge=0, lt=BARS_MAX)]


class Section(BaseModel):
    """A named place in the form, such as Verse at bar 0."""

    name: Label
    bar: Bar


class Key(BaseModel):
    """The key from a bar on: sharps, or flats below zero."""

    bar: Bar
    fifths: int = Field(ge=-7, le=7)
    minor: bool = False


class Meter(BaseModel):
    bar: Bar
    beats: int = Field(ge=1, le=16)
    unit: Literal[2, 4, 8, 16]


class Tempo(BaseModel):
    bar: Bar
    bpm: float = Field(ge=20, le=300)
    text: Label = ""


class Text(BaseModel):
    """A chord symbol or a direction, over the staves at a time."""

    at: Time = Field(ge=0, lt=LONGEST)
    text: Label


class Sign(Lean):
    """What a bar's lines say: repeats, endings, jumps, and where a line of the page ends."""

    @staticmethod
    def always():
        return {"bar"}

    bar: Bar
    # A repeat starts with this bar; one ends with it, played `end` times in all.
    start: bool = False
    end: int = Field(default=0, ge=0, le=9)
    # Heard only these times through.
    volta: list[Annotated[int, Field(ge=1, le=9)]] = Field(default_factory=list, max_length=9)
    mark: Literal["", "segno", "coda", "to coda", "fine"] = ""
    jump: Literal["", *(f"D.{x}.{y}" for x in "CS" for y in ("", " al Fine", " al Coda"))] = ""
    double: bool = False
    line: bool = False


class Score(Lean):
    @staticmethod
    def always():
        return {"title", "bpm", "bars", "sections", "parts"}

    title: Label = "Untitled"
    bpm: float = Field(ge=45, le=200, default=102)
    bars: int = Field(ge=1, le=BARS_MAX, default=1)
    sections: list[Section] = Field(default_factory=list, max_length=BARS_MAX)
    parts: list[Part] = Field(default_factory=list, max_length=12)
    composer: Label = ""
    keys: list[Key] = Field(default_factory=list, max_length=BARS_MAX)
    meters: list[Meter] = Field(default_factory=list, max_length=BARS_MAX)
    tempos: list[Tempo] = Field(default_factory=list, max_length=BARS_MAX)
    signs: list[Sign] = Field(default_factory=list, max_length=BARS_MAX)
    chords: list[Text] = Field(default_factory=list, max_length=2048)
    texts: list[Text] = Field(default_factory=list, max_length=1024)
    # How long the first bar is when it is only the way in; 0: a whole bar.
    pickup: Time = Field(default=0, ge=0, lt=32)
    # Where the second of two eighths falls when played, in hundredths of the beat: 50 is straight, 67 a triplet.
    swing: int = Field(default=50, ge=50, le=75)

    def meter(self, bar):
        """`(beats, unit)` in a bar."""
        found = [m for m in self.meters if m.bar <= bar]
        return (found[-1].beats, found[-1].unit) if found else (4, 4)

    def key(self, bar):
        return next((k for k in reversed(self.keys) if k.bar <= bar), None) or Key(bar=0, fifths=0)

    def starts(self):
        """The time each bar starts, and the last one ends."""
        at, found = 0, [0]
        for i in range(self.bars):
            beats, unit = self.meter(i)
            at = q(at + (self.pickup if i == 0 and self.pickup else BAR * beats / unit))
            found.append(at)
        return found

    @property
    def total(self):
        return self.starts()[-1]

    @model_validator(mode="after")
    def check(self):
        for of in (self.sections, self.keys, self.meters, self.tempos, self.signs):
            bars = [x.bar for x in of]
            if bars != sorted(set(bars)) or any(b >= self.bars for b in bars):
                raise ValueError(
                    "Sections start in order, each at a bar of its own."
                    if of is self.sections
                    else "What a bar says has to be said in order, once, in a bar there is."
                )
        beats, unit = self.meter(0)
        if self.pickup >= BAR * beats / unit:
            raise ValueError("A pickup is shorter than a bar.")
        total = self.total
        for of in (self.chords, self.texts):
            times = [x.at for x in of]
            if times != sorted(set(times)) or any(t >= total for t in times):
                raise ValueError("Chord symbols and texts go in order, one at a time, inside the song.")
        for part in self.parts:
            if any(n.start + n.length > total + 1e-6 for n in part.notes):
                raise ValueError("A note runs past the end of the song. Add bars first.")
            if any((c.at + c.bars) * BAR > total + 1e-6 for c in part.clips):
                raise ValueError("A recording runs past the end of the song. Add bars first.")
            if self.tempos and part.clips and any(t.bpm != self.bpm for t in self.tempos):
                raise ValueError("A song with a recording keeps one tempo: the recording has its own.")
        return self


# ---- The order bars are heard in


def order(score):
    """The bars as they are heard: repeats, endings and jumps followed."""
    signs = {s.bar: s for s in score.signs}
    none = Sign(bar=0)

    def block(bar):
        """The endings of the repeat a bar is in: the times through that they are for."""
        lo = max((b for b, s in signs.items() if s.start and b <= bar), default=0)
        hi = min((b for b, s in signs.items() if s.start and b > bar), default=score.bars)
        return [t for b, s in signs.items() if lo <= b < hi for t in s.volta]

    heard, bar, back, time, jumped, to_coda = [], 0, 0, 1, False, False
    while bar < score.bars and len(heard) < 4 * BARS_MAX:
        s = signs.get(bar, none)
        if s.start and bar != back:
            back, time = bar, 1
        # After a jump everything goes once, by its last ending.
        now = max(block(bar), default=1) if jumped else time
        if s.volta and now not in s.volta:
            bar += 1
            continue
        heard.append(bar)
        if jumped and s.mark == "fine":
            break
        if jumped and to_coda and s.mark == "to coda":
            bar = next((b for b in sorted(signs) if signs[b].mark == "coda" and b > bar), score.bars)
            continue
        if s.end and not jumped:
            times = max(s.end, max(block(bar), default=0))
            if time < times:
                bar, time = back, time + 1
                continue
            back, time = bar + 1, 1
        if s.jump and not jumped:
            jumped, to_coda = True, "Coda" in s.jump
            segno = next((b for b in sorted(signs) if signs[b].mark == "segno"), 0)
            bar = segno if s.jump.startswith("D.S") else 0
            continue
        bar += 1
    return heard


# ---- Writing times as signs

SIGNS = {
    16: ("whole", 0),
    12: ("half", 1),
    8: ("half", 0),
    6: ("quarter", 1),
    4: ("quarter", 0),
    3: ("eighth", 1),
    2: ("eighth", 0),
    1.5: ("16th", 1),
    1: ("16th", 0),
    0.75: ("32nd", 1),
    0.5: ("32nd", 0),
    0.25: ("64th", 0),
    24: ("whole", 1),
    32: ("breve", 0),
}
LENGTHS = sorted(SIGNS, reverse=True)
CLOSE = 1e-6


def beats_of(beats, unit):
    """Where a bar's beats start, as they are felt: 6/8 in two, 7/8 as 2+2+3."""
    one = BAR / unit
    if unit >= 8 and beats % 3 == 0 and beats > 3:
        sizes = [3] * (beats // 3)
    elif unit >= 8 and beats > 4:
        sizes = [2] * ((beats - 3) // 2) + [3] if beats % 2 else [2] * (beats // 2)
        if beats == 5:
            sizes = [3, 2]
    elif unit >= 8:
        sizes = [beats]
    else:
        sizes = [1] * beats
    at, found = 0, []
    for size in sizes:
        found.append(at)
        at += size * one
    return found


def largest(limit):
    return next((n for n in LENGTHS if n <= limit + CLOSE), LENGTHS[-1])


def spelled(at, end, size, beats, meter):
    """
    A stretch of a bar as signs: `(start, length)`, both from the bar's start. Syncopations are tied across the beats so that
    each beat shows, and what starts a bar or its second half may be as long as it is.
    """
    while at < end - CLOSE:
        left = end - at
        on = any(abs(at - b) < CLOSE for b in beats)
        if (
            at < CLOSE
            or (on and meter == (4, 4) and abs(at - 8) < CLOSE)
            or (on and meter[0] == 3 and meter[1] < 8)
        ):
            free = size - at
        else:
            free = next((b for b in beats if b > at + CLOSE), size) - at
        if not on and abs(at - round(at)) > CLOSE:
            # Off the sixteenths: first back onto them.
            free = min(free, -(-at // 1) - at)
        length = largest(min(free, left))
        yield q(at), min(length, q(left)) if length > left else length
        at += length


class Event:
    """One sign on a staff: a note's (`i`, its index) or a rest's (None), tied to those beside it, in a tuplet or not."""

    __slots__ = ("bar", "first", "i", "last", "length", "next", "prev", "sign", "start", "tuplet")

    def __init__(self, start, length, i, prev=False, nxt=False, sign=None, tuplet=None, bar=False):
        self.start, self.length, self.i, self.prev, self.next = start, length, i, prev, nxt
        self.sign = sign or length
        self.tuplet, self.first, self.last = tuplet, False, False
        self.bar = bar  # a rest for the whole bar


def measures(part, score):
    """What each bar of a part shows."""
    starts = score.starts()
    spells = [(n.start, q(n.start + n.length), i) for i, n in enumerate(part.notes)]
    stretches, t = [], 0
    for start, end, i in spells:
        if start > t:
            stretches.append((t, start, None))
        stretches.append((start, end, i))
        t = end
    if t < starts[-1]:
        stretches.append((t, starts[-1], None))
    result, k = [], 0
    for b in range(score.bars):
        lo, hi = starts[b], starts[b + 1]
        size, meter = hi - lo, score.meter(b)
        beats = beats_of(*meter)
        if b == 0 and score.pickup:
            # A way in ends where the first whole bar starts, and its beats are counted back from there.
            full = BAR * meter[0] / meter[1]
            beats = [x - (full - size) for x in beats if x >= full - size - CLOSE]
        events = []
        tuplets = [u for u in part.tuplets if u.start < hi - CLOSE and u.start + u.length > lo + CLOSE]
        while k and stretches[k - 1][1] > lo:
            k -= 1
        j = k
        while j < len(stretches) and stretches[j][0] < hi - CLOSE:
            a, z, i = max(stretches[j][0], lo), min(stretches[j][1], hi), stretches[j][2]
            if i is None and a <= lo and z >= hi and not tuplets:
                events.append(Event(lo, q(size), None, bar=True))
                j += 1
                continue
            at = a
            while at < z - CLOSE:
                u = next((u for u in tuplets if u.start <= at + CLOSE < u.start + u.length), None)
                until = min(
                    z,
                    *(
                        [u.start + u.length]
                        if u
                        else [v.start for v in tuplets if v.start > at + CLOSE]
                    ),
                    z,
                )
                if u:
                    scale = u.n / u.m
                    place, left = at, (until - at) * scale
                    while left > CLOSE:
                        sign = largest(left)
                        real = min(sign, left) / scale
                        events.append(Event(q(place), q(real), i, sign=sign, tuplet=u))
                        place, left = place + real, left - sign
                else:
                    for s, d in spelled(at - lo, until - lo, size, beats, meter):
                        events.append(Event(q(s + lo), d, i))
                at = until
            j += 1
        k = max(0, j - 1)
        for e in events:
            if e.i is not None:
                n = part.notes[e.i]
                e.prev = e.start > n.start + CLOSE
                e.next = e.start + e.length < n.start + n.length - CLOSE
        for x, e in enumerate(events):
            if e.tuplet:
                e.first = x == 0 or events[x - 1].tuplet is not e.tuplet
                e.last = x + 1 == len(events) or events[x + 1].tuplet is not e.tuplet
        result.append(events)
    return result


# ---- MusicXML

SHARPS = [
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
FLATS = [
    ("C", 0),
    ("D", -1),
    ("D", 0),
    ("E", -1),
    ("E", 0),
    ("F", 0),
    ("G", -1),
    ("G", 0),
    ("A", -1),
    ("A", 0),
    ("B", -1),
    ("B", 0),
]


def signature(fifths):
    """The steps a key alters."""
    return (
        dict.fromkeys("FCGDAEB"[:fifths], 1)
        if fifths > 0
        else dict.fromkeys("BEADGCF"[: -fifths or 0] if fifths else "", -1)
    )


def spelling(pitch, fifths, spell=""):
    """`(step, alter, octave)` of a pitch: as the key has it, else with sharps in sharp keys and flats in flat ones."""
    key = signature(fifths)
    if not spell:
        for step, alter in key.items():
            natural = dict(zip("CDEFGAB", [0, 2, 4, 5, 7, 9, 11]))[step]
            if (natural + alter) % 12 == pitch % 12:
                return step, alter, (pitch - alter) // 12 - 1
    step, alter = (FLATS if spell == "flat" or (not spell and fifths < 0) else SHARPS)[pitch % 12]
    return step, alter, pitch // 12 - 1


def sub(parent, tag, text=None, **attrs):
    node = ET.SubElement(parent, tag, attrs)
    if text is not None:
        node.text = str(text)
    return node


def short(name):
    """What a long song's later lines call a voice: Lead stays Lead, Voice 2 is V2."""
    if len(name) <= 6:
        return name
    return "".join(w if w.isdigit() else w[0] for w in name.split())[:6]


def score_xml(score, preview=False):
    root = ET.Element("score-partwise", version="4.0")
    sub(sub(root, "work"), "work-title", score.title)
    if score.composer:
        sub(sub(root, "identification"), "creator", score.composer, type="composer")
    parts = sub(root, "part-list")
    # As few divisions as the times need.
    times = [x for p in score.parts for n in p.notes for x in (n.start, n.length)]
    times += [x.at for x in (*score.chords, *score.texts)] + [score.pickup]
    fine = (
        1
        if all(isinstance(x, int) for x in times) and not any(p.tuplets for p in score.parts)
        else FINE
    )
    for j, part in enumerate(score.parts):
        ident = f"P{j + 1}"
        listed = sub(parts, "score-part", id=ident)
        sub(listed, "part-name", "" if preview else part.name)
        if score.bars > 1:
            # Each new line says whose staff is whose.
            sub(listed, "part-abbreviation", short(part.name))
        staff = sub(root, "part", id=ident)
        Writer(score, part, j, staff, fine, preview).write()
    ET.indent(root)
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


KINDS = [
    (r"(maj|M|Δ|\^)(7|9|11|13)(.*)", "major-{}"),
    (r"(?:mM|m\(?maj)7\)?(.*)", "major-minor"),
    (r"(?:m7b5|ø7?|m7\(b5\))(.*)", "half-diminished"),
    (r"(?:dim7|°7|o7)(.*)", "diminished-seventh"),
    (r"(?:dim|°|o)(.*)", "diminished"),
    (r"(?:m|min|-)(6|7|9|11|13)(.*)", "minor-{}"),
    (r"(?:m|min|-)(.*)", "minor"),
    (r"(?:aug|\+)(.*)", "augmented"),
    (r"sus2(.*)", "suspended-second"),
    (r"(?:7)?sus4?(.*)", "suspended-fourth"),
    (r"6(.*)", "major-sixth"),
    (r"(7|9|11|13)(.*)", "dominant-{}"),
]
NAMES = {"7": "seventh", "9": "ninth", "11": "11th", "13": "13th", "6": "sixth"}


class Writer:
    """One part's staff, bar by bar."""

    def __init__(self, score, part, j, staff, fine, preview):
        self.score, self.part, self.j, self.staff, self.fine, self.preview = (
            score,
            part,
            j,
            staff,
            fine,
            preview,
        )
        self.starts = score.starts()
        self.signs = {s.bar: s for s in score.signs}
        self.slurs = {}

    def write(self):
        for b, events in enumerate(measures(self.part, self.score)):
            self.bar(b, events)

    def direction(self, bar, kind, text=None, placement="above", **attrs):
        d = sub(bar, "direction", placement=placement)
        return d, sub(sub(d, "direction-type"), kind, text, **attrs)

    def bar(self, b, events):
        score, sign = self.score, self.signs.get(b)
        way_in = bool(score.pickup)
        bar = sub(
            self.staff,
            "measure",
            number=str(b if way_in else b + 1),
            **({"implicit": "yes"} if way_in and not b else {}),
        )
        if sign and sign.line and b:
            sub(bar, "print", **{"new-system": "yes"})
        self.attributes(bar, b)
        if sign and (sign.start or sign.volta):
            line = sub(bar, "barline", location="left")
            if sign.start:
                sub(line, "bar-style", "heavy-light")
            before = self.signs.get(b - 1)
            if sign.volta and not (before and before.volta == sign.volta and not before.end):
                self.ending(line, sign, "start")
            if sign.start:
                sub(line, "repeat", direction="forward")
        if self.j == 0:
            self.over(bar, b, sign)
        self.alterations = {}
        self.slides = None
        todo = (
            [x for x in (*[(c.at, 0, c) for c in score.chords], *[(t.at, 1, t) for t in score.texts])]
            if self.j == 0
            else []
        )
        lo, hi = self.starts[b], self.starts[b + 1]
        todo = sorted((x for x in todo if lo <= x[0] < hi), key=lambda x: x[:2])
        for k, e in enumerate(events):
            while todo and todo[0][0] < e.start + e.length - CLOSE:
                at, kind, x = todo.pop(0)
                (self.words if kind else self.harmony)(bar, x.text, at - e.start)
            self.lines(bar, e)
            self.sign(bar, b, events, k, e)
            self.closing(bar, e)
        last = b == score.bars - 1
        after = self.signs.get(b + 1)
        stops = sign and sign.volta and not (after and after.volta == sign.volta and not sign.end)
        if last or (sign and (sign.end or sign.double or stops)):
            line = sub(bar, "barline", location="right")
            sub(
                line,
                "bar-style",
                "light-heavy" if last or sign.end else "light-light" if sign.double else "regular",
            )
            if stops:
                self.ending(line, sign, "stop")
            if sign and sign.end:
                sub(
                    line,
                    "repeat",
                    direction="backward",
                    **({"times": str(sign.end)} if sign.end > 2 else {}),
                )

    def ending(self, line, sign, kind):
        number = ", ".join(map(str, sign.volta))
        sub(line, "ending", (number + ".") if kind == "start" else None, number=number, type=kind)

    def attributes(self, bar, b):
        score = self.score
        key = next((k for k in score.keys if k.bar == b), None)
        meter = next((m for m in score.meters if m.bar == b), None)
        if b and not key and not meter:
            return
        attr = sub(bar, "attributes")
        if b == 0:
            sub(attr, "divisions", 4 * self.fine)
        if b == 0 or key:
            node, k = sub(attr, "key"), score.key(b)
            sub(node, "fifths", k.fifths)
            if k.minor:
                sub(node, "mode", "minor")
        if b == 0 or meter:
            beats, unit = score.meter(b)
            time = sub(attr, "time")
            sub(time, "beats", beats)
            sub(time, "beat-type", unit)
        if b == 0:
            sign, line = CLEFS[self.part.display_clef()]
            clef = sub(attr, "clef")
            sub(clef, "sign", sign)
            sub(clef, "line", line)

    def over(self, bar, b, sign):
        """What stands over all the staves at the start of a bar."""
        score = self.score
        for section in score.sections:
            if section.bar == b:
                self.direction(bar, "rehearsal", section.name)
        tempo = next((t for t in score.tempos if t.bar == b), None)
        if tempo or (b == 0 and not self.preview):
            bpm = tempo.bpm if tempo else score.bpm
            if tempo and tempo.text:
                self.direction(bar, "words", tempo.text, **{"font-weight": "bold"})
            d, met = self.direction(bar, "metronome")
            sub(met, "beat-unit", "quarter")
            sub(met, "per-minute", f"{bpm:g}")
            sub(d, "sound", tempo=f"{bpm:g}")
        if b == 0 and score.swing > 50:
            self.direction(bar, "words", "Swing", **{"font-style": "italic"})
        if sign and sign.mark in ("segno", "coda"):
            self.direction(bar, sign.mark)
        if sign and (sign.jump or sign.mark in ("fine", "to coda")):
            said = sign.jump or {"fine": "Fine", "to coda": "To Coda"}[sign.mark]
            d, _ = self.direction(bar, "words", said, placement="below", **{"font-style": "italic"})
            attrs = {
                "D.C": {"dacapo": "yes"},
                "D.S": {"dalsegno": "segno"},
                "Fin": {"fine": "yes"},
                "To ": {"tocoda": "coda"},
            }
            sub(d, "sound", **attrs[said[:3]])

    def offset(self, node, late):
        if late > CLOSE:
            sub(node, "offset", round(late * self.fine))

    def words(self, bar, text, late):
        d, _ = self.direction(bar, "words", text, **{"font-style": "italic"})
        self.offset(d, late)

    def harmony(self, bar, text, late):
        found = re.fullmatch(r"([A-G])([#b♯♭]?)([^/]*)(?:/([A-G])([#b♯♭]?))?", text.strip())
        if not found:
            return self.words(bar, text, late)
        step, alter, kind, bass, bass_alter = found.groups()
        node = sub(bar, "harmony")
        root = sub(node, "root")
        sub(root, "root-step", step)
        signs = {"#": 1, "♯": 1, "b": -1, "♭": -1}
        if alter:
            sub(root, "root-alter", signs[alter])
        value = "major" if not kind else "other"
        for pattern, name in KINDS:
            m = re.fullmatch(pattern, kind)
            if m and not m.groups()[-1]:
                value = name.format(
                    NAMES.get(next((g for g in m.groups() if g in NAMES), ""), "seventh")
                )
                break
        sub(node, "kind", value).set("text", kind)
        if bass:
            node_bass = sub(node, "bass")
            sub(node_bass, "bass-step", bass)
            if bass_alter:
                sub(node_bass, "bass-alter", signs[bass_alter])
        self.offset(node, late)

    def lines(self, bar, e):
        """Dynamics and the lines that start with a sign."""
        if e.i is not None and not e.prev and self.part.notes[e.i].dynamic:
            _, node = self.direction(bar, "dynamics", placement="below")
            sub(node, self.part.notes[e.i].dynamic)
        for n, s in enumerate(self.part.spans):
            if s.kind != "slur" and e.start - CLOSE <= s.start < e.start + e.length - CLOSE:
                number = str(n % 6 + 1)
                if s.kind in ("8va", "8vb"):
                    self.direction(
                        bar,
                        "octave-shift",
                        type="down" if s.kind == "8va" else "up",
                        size="8",
                        number=number,
                    )
                else:
                    self.direction(bar, "wedge", placement="below", type=s.kind, number=number)

    def closing(self, bar, e):
        for n, s in enumerate(self.part.spans):
            if s.kind != "slur" and e.start + CLOSE < s.end <= e.start + e.length + CLOSE:
                kind = "octave-shift" if s.kind in ("8va", "8vb") else "wedge"
                attrs = {"size": "8"} if kind == "octave-shift" else {}
                self.direction(
                    bar,
                    kind,
                    placement="below" if kind == "wedge" else "above",
                    type="stop",
                    number=str(n % 6 + 1),
                    **attrs,
                )

    def pitch(self, el, pitch, b, spell, tied=False):
        """Writes a pitch; the accidental it needs, if any. A note tied over the barline keeps its own without a new one."""
        fifths = self.score.key(b).fifths
        # Written an octave away under an 8va.
        step, alter, octave = spelling(pitch, fifths, spell)
        node = sub(el, "pitch")
        sub(node, "step", step)
        if alter:
            sub(node, "alter", alter)
        sub(node, "octave", octave)
        if tied:
            return None
        was = self.alterations.get((step, octave), signature(fifths).get(step, 0))
        self.alterations[step, octave] = alter
        return {1: "sharp", -1: "flat", 0: "natural"}[alter] if was != alter else None

    def sign(self, bar, b, events, k, e):
        n = None if e.i is None else self.part.notes[e.i]
        kind, dots = SIGNS[e.sign] if e.sign in SIGNS else SIGNS[largest(e.sign)]
        if n and not e.prev:
            for g in n.grace:
                el = sub(bar, "note")
                sub(el, "grace", slash="yes")
                accidental = self.pitch(el, g, b, n.spell)
                sub(el, "type", "eighth")
                if accidental:
                    sub(el, "accidental", accidental)
                sub(el, "stem", "up")
        for head, pitch in enumerate([None] if n is None else sorted([n.pitch, *n.chord])):
            el = sub(bar, "note")
            if head:
                sub(el, "chord")
            accidental = None
            if n is None:
                sub(el, "rest", **({"measure": "yes"} if e.bar else {}))
            else:
                accidental = self.pitch(el, pitch, b, n.spell, e.prev and e.start == self.starts[b])
            sub(el, "duration", round(e.length * self.fine))
            ties = (["stop"] if e.prev else []) + (["start"] if e.next else [])
            for tie in ties if n else []:
                sub(el, "tie", type=tie)
            if not e.bar:
                sub(el, "type", kind)
                for _ in range(dots):
                    sub(el, "dot")
            if accidental:
                sub(el, "accidental", accidental)
            if e.tuplet:
                mod = sub(el, "time-modification")
                sub(mod, "actual-notes", e.tuplet.n)
                sub(mod, "normal-notes", e.tuplet.m)
            if n and n.stem:
                sub(el, "stem", n.stem)
            if head:
                if ties:
                    notation = sub(el, "notations")
                    for tie in ties:
                        sub(notation, "tied", type=tie)
                continue
            if n:
                self.beams(el, b, events, k, e)
            self.notations(el, n, e, ties if n else [])
            if n and not e.prev:
                self.lyrics(el, n)

    def beams(self, el, b, events, k, e):
        meter = self.score.meter(b)
        lo = self.starts[b]
        shift = BAR * meter[0] / meter[1] - (self.starts[1] - lo) if b == 0 and self.score.pickup else 0
        beats = beats_of(*meter)

        def beat(x):
            return sum(at <= x.start - lo + shift + CLOSE for at in beats)

        def joined(z, limit):
            return (
                0 <= z < len(events)
                and events[z].i is not None
                and events[z].sign <= limit
                and beat(events[z]) == beat(e)
                and events[z].tuplet is e.tuplet
            )

        for level, limit in [(1, 3), (2, 1.5), (3, 0.75), (4, 0.25)]:
            if e.sign > limit:
                continue
            left, right = joined(k - 1, limit), joined(k + 1, limit)
            if left or right:
                sub(
                    el,
                    "beam",
                    "continue" if left and right else "end" if left else "begin",
                    number=str(level),
                )
            elif level > 1 and (joined(k - 1, 3) or joined(k + 1, 3)):
                sub(
                    el,
                    "beam",
                    "backward hook" if joined(k - 1, 3) else "forward hook",
                    number=str(level),
                )

    def notations(self, el, n, e, ties):
        found = []

        def add(tag, text=None, **attrs):
            found.append((tag, text, attrs))

        for tie in ties:
            add("tied", type=tie)
        if n:
            for x, s in enumerate(self.part.spans):
                if s.kind != "slur":
                    continue
                number = str(x % 6 + 1)
                notes = [m for m in self.part.notes if s.start - CLOSE <= m.start < s.end - CLOSE]
                if len(notes) > 1 and notes[-1] is n and not e.prev:
                    add("slur", type="stop", number=number)
                if len(notes) > 1 and notes[0] is n and not e.prev:
                    add("slur", type="start", number=number)
        if e.tuplet and e.first != e.last:
            add("tuplet", type="start" if e.first else "stop", bracket="yes")
        marks = [] if n is None else n.marks
        said = {
            "staccato": "staccato",
            "staccatissimo": "staccatissimo",
            "tenuto": "tenuto",
            "accent": "accent",
        }
        said |= {"marcato": "strong-accent", "breath": "breath-mark"}
        ornaments = {
            "trill": "trill-mark",
            "mordent": "mordent",
            "inverted mordent": "inverted-mordent",
            "turn": "turn",
        }
        first, last = not e.prev, not e.next
        articulations = [said[m] for m in marks if m in said and (last if m == "breath" else first)]
        trills = [ornaments[m] for m in marks if m in ornaments and first]
        if (
            not found
            and not articulations
            and not trills
            and not (set(marks) & {"fermata", "tremolo", "arpeggio", "slide"})
            and not self.slides
        ):
            return
        node = sub(el, "notations")
        for tag, text, attrs in found:
            sub(node, tag, text, **attrs)
        if self.slides and first and n:
            sub(node, "glissando", type="stop", number="1", **{"line-type": "solid"})
            self.slides = None
        if "slide" in marks and last:
            sub(node, "glissando", type="start", number="1", **{"line-type": "solid"})
            self.slides = True
        if trills or ("tremolo" in marks and first):
            box = sub(node, "ornaments")
            for tag in trills:
                sub(box, tag)
            if "tremolo" in marks:
                sub(box, "tremolo", 3, type="single")
        if articulations:
            box = sub(node, "articulations")
            for tag in articulations:
                sub(box, tag)
        if "fermata" in marks and last:
            sub(node, "fermata")
        if "arpeggio" in marks and first:
            sub(node, "arpeggiate")

    def lyrics(self, el, n):
        for number, word in enumerate([n.word, *n.verses]):
            if not word:
                continue
            lyric = sub(el, "lyric", number=str(number + 1))

            def said(m, number=number):
                return m.word if not number else m.verses[number - 1] if number <= len(m.verses) else ""

            # "re-" goes on in the next note that has a word.
            before = next(
                (said(m) for m in reversed(self.part.notes) if m.start < n.start and said(m)), ""
            )
            goes_on, goes_in = len(word) > 1 and word.endswith("-"), before.endswith("-")
            sub(
                lyric,
                "syllabic",
                {(0, 0): "single", (1, 0): "begin", (1, 1): "middle"}.get((goes_on, goes_in), "end"),
            )
            sub(lyric, "text", word[:-1] if goes_on else word)


# ---- MIDI

PROGRAMS = {
    "tine": 4,
    "piano": 0,
    "organ": 16,
    "strings": 48,
    "guitar": 24,
    "bass": 32,
    "flute": 73,
    "brass": 61,
    "choir": 52,
    "marimba": 12,
}


def loudness(part):
    """How loud each note is, 1 to 127, by the dynamics and hairpins before it."""
    now, found = DYNAMICS["mf"], []
    for n in part.notes:
        if n.dynamic:
            now = DYNAMICS[n.dynamic]
        level = now
        for s in part.spans:
            if s.kind in ("crescendo", "diminuendo") and s.start <= n.start < s.end:
                level += (
                    (1 if s.kind == "crescendo" else -1) * 24 * (n.start - s.start) / (s.end - s.start)
                )
        level *= 1.18 if "accent" in n.marks else 1.3 if "marcato" in n.marks else 1
        found.append(int(max(1, min(127, level))))
    return found


def midi(score):
    """The song as it is heard, repeats played out."""
    doc = mido.MidiFile(ticks_per_beat=480)
    starts, heard = score.starts(), order(score)
    for j, part in enumerate(score.parts):
        tr = doc.add_track(part.name or f"Voice {j + 1}")
        channel = j + int(j >= 9)
        events = [(0, 0, mido.Message("program_change", program=PROGRAMS[part.sound], channel=channel))]
        levels, at, meter, bpm = loudness(part), 0, None, None
        for b in heard:
            lo, hi = starts[b], starts[b + 1]
            tempo = next((t.bpm for t in reversed(score.tempos) if t.bar <= b), score.bpm)
            if j == 0 and tempo != bpm:
                events.append((at, 0, mido.MetaMessage("set_tempo", tempo=mido.bpm2tempo(tempo))))
                bpm = tempo
            if j == 0 and score.meter(b) != meter:
                meter = score.meter(b)
                events.append(
                    (
                        at,
                        0,
                        mido.MetaMessage("time_signature", numerator=meter[0], denominator=meter[1]),
                    )
                )
            for n, level in zip(part.notes, levels):
                if not lo <= n.start < hi:
                    continue
                start = at + n.start - lo
                length = n.length * (0.5 if {"staccato", "staccatissimo"} & set(n.marks) else 1)
                if n.word:
                    word = n.word.replace("’", "'").encode("latin-1", "replace").decode("latin-1")
                    events.append((start, 1, mido.MetaMessage("lyrics", text=word)))
                for p in [n.pitch, *n.chord]:
                    events.append(
                        (start, 2, mido.Message("note_on", note=p, channel=channel, velocity=level))
                    )
                    events.append(
                        (start + length, -1, mido.Message("note_off", note=p, channel=channel))
                    )
            at += hi - lo
        events.append((at, 9, mido.MetaMessage("end_of_track")))
        now = 0
        for t, _, message in sorted(events, key=lambda x: (round(x[0] * 120), x[1])):
            tick = round(t * 120)
            tr.append(message.copy(time=max(0, tick - now)))
            now = max(now, tick)
    output = BytesIO()
    doc.save(file=output)
    return output.getvalue()


# ---- Engraving


def render(score):
    if not score.parts:
        return ""
    # Verovio stores its font path per thread, including the test HTTP worker.
    verovio.setDefaultResourcePath(str(files("verovio") / "data"))
    tk = verovio.toolkit()
    long = score.bars > 1
    broken = any(s.line for s in score.signs)
    tk.setOptions(
        {
            # A longer song wraps into lines of about three bars, so that its notes are large enough to take hold of.
            "pageWidth": 1900 if long else 1540,
            "pageHeight": 12000 if long else 18000,
            "pageMarginLeft": 32,
            "pageMarginRight": 32,
            "pageMarginTop": 40,
            "pageMarginBottom": 50,
            "header": "none",
            "footer": "none",
            "adjustPageHeight": True,
            "adjustPageWidth": not long,
            # Room beside each staff for what its voice is called and does.
            "spacingStaff": 28 if long and len(score.parts) > 1 else 10,
            "minLastJustification": 0.6 if long else 0.0,
            "justifyVertically": False,
            "svgViewBox": True,
            "svgHtml5": True,
            "svgTextAsPaths": True,
            "svgFormatRaw": True,
            "lyricSize": 4.3,
            "lyricWordSpace": 1.55,
            "spacingLinear": 0.4 if long else 0.66,
            "spacingNonLinear": 0.58,
            "breaks": "smart" if broken else "auto" if long else "none",
            **({"breaksSmartSb": 0.0} if broken else {}),
        }
    )
    if not tk.loadData(score_xml(score, True).decode()):
        raise ValueError("Could not engrave these notes.")
    # A long song is several drawings, one under the other.
    svg = "".join(tk.renderToSVG(page) for page in range(1, tk.getPageCount() + 1))
    svg = re.sub(r' data-(?:id|class)="[^"]*"', "", svg)
    # Staves and notes come bar by bar, each bar voice by voice. Share the resolved clef with hit testing so a click has
    # the same pitch as the engraving, and where each bar starts and how long it is.
    starts = score.starts()
    staves = iter(
        (b, j, p.display_clef()) for b in range(score.bars) for j, p in enumerate(score.parts)
    )

    def staff(_):
        b, j, clef = next(staves)
        where = f'data-bar="{b}" data-from="{starts[b]}" data-size="{q(starts[b + 1] - starts[b])}"'
        return f' class="staff" data-clef="{clef}" data-part="{j}" {where}>'

    svg = re.sub(r' class="staff">', staff, svg)
    # The SVG may split one logical note at beat lines. Mark every fragment together, and every head of a chord.
    matches = list(re.finditer(r'<g(?: [^>]*?)? class="(note|rest|mRest)">', svg))
    cut = [measures(part, score) for part in score.parts]
    values = []
    for b in range(score.bars):
        for j, bars in enumerate(cut):
            for e in bars[b]:
                n = None if e.i is None else score.parts[j].notes[e.i]
                if n and not e.prev:
                    values += [(j, e, True)] * len(n.grace)
                values += [(j, e, False)] * (1 if n is None else 1 + len(n.chord))
    if len(matches) != len(values):
        raise ValueError("Unexpected number of noteheads.")
    result, end = [], 0
    for match, (j, e, grace) in zip(matches, values):
        data = f' data-part="{j}" data-start="{e.start}" data-length="{e.length}" data-index="{-1 if e.i is None else e.i}"'
        whole = svg[match.start() : match.end() - 1].replace('class="mRest"', 'class="rest"')
        if grace:
            whole, data = whole.replace('class="note"', 'class="grace"'), ""
        result += [svg[end : match.start()], whole, data]
        end = match.end() - 1
    return "".join([*result, svg[end:]])
