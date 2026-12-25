"""The score uses integer sixteenth notes. Engraving and MIDI share one timeline."""

import re
import xml.etree.ElementTree as ET
from importlib.resources import files
from io import BytesIO
from typing import Annotated, Literal

import mido
import verovio
from pydantic import BaseModel, Field, StringConstraints, model_validator

Label = Annotated[str, StringConstraints(max_length=96, pattern=r"^[^\x00-\x1f]*$")]


class Note(BaseModel):
    pitch: int = Field(ge=24, le=96)
    start: int = Field(ge=0, le=15)
    length: int = Field(ge=1, le=16)
    word: Label = ""


CLEFS = {
    "treble": ("G", 2),
    "alto": ("C", 3),
    "tenor": ("C", 4),
    "bass": ("F", 4),
}


class Part(BaseModel):
    clef: Literal["auto", "treble", "alto", "tenor", "bass"] = "auto"
    name: Label
    audio: str | None = Field(default=None, pattern=r"^[a-f0-9]{32}\.wav$")
    notes: list[Note] = Field(max_length=16)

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
            if n.start < end or n.start + n.length > 16:
                raise ValueError("Each voice must fit one bar without overlapping notes.")
            end = n.start + n.length
        return self


class Score(BaseModel):
    title: Label = "Untitled"
    bpm: int = Field(ge=45, le=200, default=102)
    parts: list[Part] = Field(default_factory=list, max_length=12)


def sub(parent, tag, text=None, **attrs):
    node = ET.SubElement(parent, tag, attrs)
    if text is not None:
        node.text = str(text)
    return node


def segments(start, end):
    while start < end:
        # Spell syncopations across beats with ties, keeping long downbeats intact.
        free = 4 - start % 4 if start % 4 else (8 if start == 8 else 16 if not start else 4)
        length = next(n for n in [16, 12, 8, 6, 4, 3, 2, 1] if n <= min(free, end - start))
        yield start, length
        start += length


def timeline(part):
    t = 0
    for i, n in enumerate(part.notes):
        for x, d in segments(t, n.start):
            yield x, d, None, False, False
        t = n.start + n.length
        for x, d in segments(n.start, t):
            yield x, d, i, x > n.start, x + d < t
    for x, d in segments(t, 16):
        yield x, d, None, False, False


def score_xml(score, preview=False):
    root = ET.Element("score-partwise", version="4.0")
    sub(sub(root, "work"), "work-title", score.title)
    parts = sub(root, "part-list")
    for j, part in enumerate(score.parts):
        ident = f"P{j + 1}"
        sub(sub(parts, "score-part", id=ident), "part-name", "" if preview else part.name)
        bar = sub(sub(root, "part", id=ident), "measure", number="1")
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
        if j == 0 and not preview:
            direction = sub(bar, "direction", placement="above")
            met = sub(sub(direction, "direction-type"), "metronome")
            sub(met, "beat-unit", "quarter")
            sub(met, "per-minute", score.bpm)
            sub(direction, "sound", tempo=str(score.bpm))
        events = list(timeline(part))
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
                sub(lyric, "syllabic", "single")
                sub(lyric, "text", n.word)
        sub(sub(bar, "barline", location="right"), "bar-style", "light-heavy")
    ET.indent(root)
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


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
        tr.append(mido.MetaMessage("end_of_track", time=(16 - end) * 120))
    output = BytesIO()
    doc.save(file=output)
    return output.getvalue()


def render(score):
    if not score.parts:
        return ""
    # Verovio stores its font path per thread, including the test HTTP worker.
    verovio.setDefaultResourcePath(str(files("verovio") / "data"))
    tk = verovio.toolkit()
    tk.setOptions(
        {
            "pageWidth": 1540,
            "pageHeight": 18000,
            "pageMarginLeft": 32,
            "pageMarginRight": 32,
            "pageMarginTop": 40,
            "pageMarginBottom": 50,
            "header": "none",
            "footer": "none",
            "adjustPageHeight": True,
            "adjustPageWidth": True,
            "spacingStaff": 10,
            "minLastJustification": 0.0,
            "justifyVertically": False,
            "svgViewBox": True,
            "svgHtml5": True,
            "svgTextAsPaths": True,
            "lyricSize": 4.3,
            "lyricWordSpace": 1.55,
            "spacingLinear": 0.66,
            "spacingNonLinear": 0.58,
            "breaks": "none",
        }
    )
    if not tk.loadData(score_xml(score, True).decode()):
        raise ValueError("Could not engrave these notes.")
    svg = tk.renderToSVG(1)
    # Share the resolved clef with hit testing so a click has the same pitch as the engraving.
    clefs = iter(p.display_clef() for p in score.parts)
    svg = re.sub(r' class="staff">', lambda _: f' class="staff" data-clef="{next(clefs)}">', svg)
    # The SVG may split one logical note at beat lines. Mark every fragment together.
    matches = list(re.finditer(r'<g [^>]*? class="(?:note|rest)">', svg))
    values = [(j, x, d, i) for j, part in enumerate(score.parts) for x, d, i, *_ in timeline(part)]
    if len(matches) != len(values):
        raise ValueError("Unexpected number of noteheads.")
    for match, (j, x, d, i) in reversed(list(zip(matches, values))):
        data = f' data-part="{j}" data-start="{x}" data-length="{d}" data-index="{i if i is not None else -1}"'
        svg = svg[: match.end() - 1] + data + svg[match.end() - 1 :]
    return svg
