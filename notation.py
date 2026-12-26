"""The score uses integer sixteenth notes from the start of the song. Engraving and MIDI share one timeline."""

import re
import xml.etree.ElementTree as ET
from importlib.resources import files
from io import BytesIO
from typing import Annotated, Literal

import mido
import verovio
from pydantic import BaseModel, Field, StringConstraints, model_validator

BAR = 16
BARS_MAX = 128
Label = Annotated[str, StringConstraints(max_length=96, pattern=r"^[^\x00-\x1f]*$")]


class Note(BaseModel):
    pitch: int = Field(ge=24, le=96)
    start: int = Field(ge=0, lt=BAR * BARS_MAX)
    length: int = Field(ge=1, le=BAR * BARS_MAX)
    word: Label = ""


CLEFS = {
    "treble": ("G", 2),
    "alto": ("C", 3),
    "tenor": ("C", 4),
    "bass": ("F", 4),
}


class Clip(BaseModel):
    """
    Whole bars of a recording: `bars` of them from bar `start` of the take, heard at bar `at` of the song. The take
    itself lies `offset` sixteenths later than its own bars say: one whose singer comes in on the and of one.
    """

    audio: str = Field(pattern=r"^[a-f0-9]{32}\.wav$")
    at: int = Field(ge=0, lt=BARS_MAX, default=0)
    start: int = Field(ge=0, lt=BARS_MAX, default=0)
    bars: int = Field(ge=1, le=BARS_MAX, default=1)
    offset: int = Field(gt=-BAR * BARS_MAX, lt=BAR * BARS_MAX, default=0)


class Part(BaseModel):
    clef: Literal["auto", "treble", "alto", "tenor", "bass"] = "auto"
    name: Label
    clips: list[Clip] = Field(default_factory=list, max_length=BARS_MAX)
    notes: list[Note] = Field(max_length=BAR * BARS_MAX)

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
            end = n.start + n.length
        return self


class Section(BaseModel):
    """A named place in the form, such as Verse at bar 0."""

    name: Label
    bar: int = Field(ge=0, lt=BARS_MAX)


class Score(BaseModel):
    title: Label = "Untitled"
    bpm: float = Field(ge=45, le=200, default=102)
    bars: int = Field(ge=1, le=BARS_MAX, default=1)
    sections: list[Section] = Field(default_factory=list, max_length=BARS_MAX)
    parts: list[Part] = Field(default_factory=list, max_length=12)

    @model_validator(mode="after")
    def check(self):
        for part in self.parts:
            if any(n.start + n.length > BAR * self.bars for n in part.notes):
                raise ValueError("A note runs past the end of the song. Add bars first.")
            if any(c.at + c.bars > self.bars for c in part.clips):
                raise ValueError("A recording runs past the end of the song. Add bars first.")
        starts = [s.bar for s in self.sections]
        if starts != sorted(set(starts)) or any(b >= self.bars for b in starts):
            raise ValueError("Sections start in order, each at a bar of its own.")
        return self


def sub(parent, tag, text=None, **attrs):
    node = ET.SubElement(parent, tag, attrs)
    if text is not None:
        node.text = str(text)
    return node


def segments(start, end):
    while start < end:
        # Spell syncopations across beats with ties, keeping long downbeats intact. Nothing crosses a barline.
        at = start % BAR
        free = 4 - at % 4 if at % 4 else (8 if at == 8 else BAR if not at else 4)
        length = next(n for n in [16, 12, 8, 6, 4, 3, 2, 1] if n <= min(free, end - start))
        yield start, length
        start += length


def timeline(part, bars=1):
    t = 0
    for i, n in enumerate(part.notes):
        for x, d in segments(t, n.start):
            yield x, d, None, False, False
        t = n.start + n.length
        for x, d in segments(n.start, t):
            yield x, d, i, x > n.start, x + d < t
    for x, d in segments(t, BAR * bars):
        yield x, d, None, False, False


def measures(part, bars):
    """The timeline cut at the barlines."""
    result = [[] for _ in range(bars)]
    for event in timeline(part, bars):
        result[event[0] // BAR].append(event)
    return result


def short(name):
    """What a long song's later lines call a voice: Lead stays Lead, Voice 2 is V2."""
    if len(name) <= 6:
        return name
    return "".join(w if w.isdigit() else w[0] for w in name.split())[:6]


def score_xml(score, preview=False):
    root = ET.Element("score-partwise", version="4.0")
    sub(sub(root, "work"), "work-title", score.title)
    parts = sub(root, "part-list")
    for j, part in enumerate(score.parts):
        ident = f"P{j + 1}"
        listed = sub(parts, "score-part", id=ident)
        sub(listed, "part-name", "" if preview else part.name)
        if score.bars > 1:
            # Each new line says whose staff is whose.
            sub(listed, "part-abbreviation", short(part.name))
        staff = sub(root, "part", id=ident)
        for bar_index, events in enumerate(measures(part, score.bars)):
            measure(staff, score, j, part, bar_index, events, preview)
    ET.indent(root)
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


def measure(staff, score, j, part, bar_index, events, preview):
    bar = sub(staff, "measure", number=str(bar_index + 1))
    if bar_index == 0:
        attr = sub(bar, "attributes")
        sub(attr, "divisions", 4)
        sub(sub(attr, "key"), "fifths", 0)
        time = sub(attr, "time")
        sub(time, "beats", 4)
        sub(time, "beat-type", 4)
        sign, line = CLEFS[part.display_clef()]
        clef = sub(attr, "clef")
        sub(clef, "sign", sign)
        sub(clef, "line", line)
    if j == 0:
        for section in score.sections:
            if section.bar == bar_index:
                direction = sub(bar, "direction", placement="above")
                sub(sub(direction, "direction-type"), "rehearsal", section.name)
    if j == 0 and bar_index == 0 and not preview:
        direction = sub(bar, "direction", placement="above")
        met = sub(sub(direction, "direction-type"), "metronome")
        sub(met, "beat-unit", "quarter")
        sub(met, "per-minute", f"{score.bpm:g}")
        sub(direction, "sound", tempo=f"{score.bpm:g}")
    alterations = {}
    for k, (x, d, i, prev, nxt) in enumerate(events):
        el = sub(bar, "note", id=f"p{j}s{x}")
        accidental = None
        if i is None:
            sub(el, "rest")
        else:
            n = part.notes[i]
            step = "CCDDEFFGGAAB"[n.pitch % 12]
            sharp = int(n.pitch % 12 in (1, 3, 6, 8, 10))
            octave = n.pitch // 12 - 1
            pitch = sub(el, "pitch")
            sub(pitch, "step", step)
            if sharp:
                sub(pitch, "alter", 1)
            sub(pitch, "octave", octave)
            # A note tied over the barline keeps its accidental without a new one.
            if not (prev and x % BAR == 0):
                if alterations.get((step, octave), 0) != sharp:
                    accidental = "sharp" if sharp else "natural"
                alterations[step, octave] = sharp
        sub(el, "duration", d)
        ties = (["stop"] if prev else []) + (["start"] if nxt else [])
        for tie in ties:
            sub(el, "tie", type=tie)
        sub(
            el,
            "type",
            {
                16: "whole",
                12: "half",
                8: "half",
                6: "quarter",
                4: "quarter",
                3: "eighth",
                2: "eighth",
                1: "16th",
            }[d],
        )
        if d in (12, 6, 3):
            sub(el, "dot")
        if accidental:
            sub(el, "accidental", accidental)
        if i is None:
            continue
        for level, lim in [(1, 3), (2, 1)]:
            if d > lim:
                continue

            def adjacent(z, limit, events=events, x=x):
                return (
                    0 <= z < len(events)
                    and events[z][0] // 4 == x // 4
                    and events[z][2] is not None
                    and events[z][1] <= limit
                )

            left, right = adjacent(k - 1, lim), adjacent(k + 1, lim)
            if left or right:
                sub(
                    el,
                    "beam",
                    "continue" if left and right else "end" if left else "begin",
                    number=str(level),
                )
            elif level == 2 and (adjacent(k - 1, 3) or adjacent(k + 1, 3)):
                sub(
                    el,
                    "beam",
                    "backward hook" if adjacent(k - 1, 3) else "forward hook",
                    number="2",
                )
        if ties:
            notation = sub(el, "notations")
            for tie in ties:
                sub(notation, "tied", type=tie)
        if not prev and n.word:
            lyric = sub(el, "lyric", number="1")
            # "re-" goes on in the next note that has a word.
            before = next((m.word for m in reversed(part.notes) if m.start < n.start and m.word), "")
            goes_on, goes_in = len(n.word) > 1 and n.word.endswith("-"), before.endswith("-")
            sub(
                lyric,
                "syllabic",
                {(0, 0): "single", (1, 0): "begin", (1, 1): "middle"}.get((goes_on, goes_in), "end"),
            )
            sub(lyric, "text", n.word[:-1] if goes_on else n.word)
    if bar_index == score.bars - 1:
        sub(sub(bar, "barline", location="right"), "bar-style", "light-heavy")


def midi(score):
    doc = mido.MidiFile(ticks_per_beat=480)
    for j, part in enumerate(score.parts):
        tr = doc.add_track(f"Voice {j + 1}")
        tr.append(mido.MetaMessage("set_tempo", tempo=mido.bpm2tempo(score.bpm)))
        tr.append(mido.MetaMessage("time_signature", numerator=4, denominator=4))
        end = 0
        for n in part.notes:
            delay = (n.start - end) * 120
            if n.word:
                word = n.word.replace("’", "'").encode("latin-1", "replace").decode("latin-1")
                tr.append(mido.MetaMessage("lyrics", text=word, time=delay))
                delay = 0
            channel = j + int(j >= 9)
            tr.append(mido.Message("note_on", note=n.pitch, channel=channel, velocity=82, time=delay))
            tr.append(mido.Message("note_off", note=n.pitch, channel=channel, time=n.length * 120))
            end = n.start + n.length
        tr.append(mido.MetaMessage("end_of_track", time=(BAR * score.bars - end) * 120))
    output = BytesIO()
    doc.save(file=output)
    return output.getvalue()


def render(score):
    if not score.parts:
        return ""
    # Verovio stores its font path per thread, including the test HTTP worker.
    verovio.setDefaultResourcePath(str(files("verovio") / "data"))
    tk = verovio.toolkit()
    long = score.bars > 1
    tk.setOptions(
        {
            # A longer song wraps into lines of about four bars.
            "pageWidth": 2600 if long else 1540,
            "pageHeight": 12000 if long else 18000,
            "pageMarginLeft": 32,
            "pageMarginRight": 32,
            "pageMarginTop": 40,
            "pageMarginBottom": 50,
            "header": "none",
            "footer": "none",
            "adjustPageHeight": True,
            "adjustPageWidth": not long,
            "spacingStaff": 10,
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
            "breaks": "auto" if long else "none",
        }
    )
    if not tk.loadData(score_xml(score, True).decode()):
        raise ValueError("Could not engrave these notes.")
    # A long song is several drawings, one under the other.
    svg = "".join(tk.renderToSVG(page) for page in range(1, tk.getPageCount() + 1))
    svg = re.sub(r' data-(?:id|class)="[^"]*"', "", svg)
    # Staves and notes come bar by bar, each bar voice by voice. Share the resolved clef with hit testing so a click has
    # the same pitch as the engraving.
    staves = iter(
        (b, j, p.display_clef()) for b in range(score.bars) for j, p in enumerate(score.parts)
    )

    def staff(_):
        b, j, clef = next(staves)
        return f' class="staff" data-clef="{clef}" data-part="{j}" data-bar="{b}">'

    svg = re.sub(r' class="staff">', staff, svg)
    # The SVG may split one logical note at beat lines. Mark every fragment together.
    matches = list(re.finditer(r'<g(?: [^>]*?)? class="(?:note|rest)">', svg))
    cut = [measures(part, score.bars) for part in score.parts]
    values = [
        (j, x, d, i) for b in range(score.bars) for j, bars in enumerate(cut) for x, d, i, *_ in bars[b]
    ]
    if len(matches) != len(values):
        raise ValueError("Unexpected number of noteheads.")
    result, end = [], 0
    for match, (j, x, d, i) in zip(matches, values):
        data = f' data-part="{j}" data-start="{x}" data-length="{d}" data-index="{i if i is not None else -1}"'
        result += [svg[end : match.end() - 1], data]
        end = match.end() - 1
    return "".join([*result, svg[end:]])
