"""Songs from MusicXML and MIDI files, as other notation programs and sequencers write them."""

import re
import xml.etree.ElementTree as ET
from io import BytesIO
from zipfile import BadZipFile, ZipFile

import mido

from notation import BARS_MAX, CLEFS, DYNAMICS, Part, Score, q

STEPS = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}
MARKS = {
    "staccato": "staccato",
    "staccatissimo": "staccatissimo",
    "tenuto": "tenuto",
    "accent": "accent",
    "strong-accent": "marcato",
    "breath-mark": "breath",
    "trill-mark": "trill",
    "mordent": "mordent",
    "inverted-mordent": "inverted mordent",
    "turn": "turn",
    "tremolo": "tremolo",
    "fermata": "fermata",
    "arpeggiate": "arpeggio",
}
SOUNDING = [
    (0, 7, "piano"),
    (8, 15, "marimba"),
    (16, 23, "organ"),
    (24, 31, "guitar"),
    (32, 39, "bass"),
    (40, 51, "strings"),
]
SOUNDING += [(52, 55, "choir"), (56, 71, "brass"), (72, 79, "flute")]


def text(node, path, default=""):
    found = node.findtext(path)
    return found.strip() if found else default


def label(words):
    return re.sub(r"[\x00-\x1f]", " ", words).strip()[:96]


def pitch_of(note):
    at = note.find("pitch")
    if at is None:
        return None
    alter = round(float(text(at, "alter", "0")))
    return max(
        24, min(96, 12 * (int(text(at, "octave", "4")) + 1) + STEPS[text(at, "step", "C")] + alter)
    )


def unzipped(data):
    if data[:2] != b"PK":
        return data
    try:
        with ZipFile(BytesIO(data)) as box:
            names = [
                n
                for n in box.namelist()
                if n.endswith((".xml", ".musicxml")) and not n.startswith("META-INF")
            ]
            if not names or box.getinfo(names[0]).file_size > 60_000_000:
                raise ValueError("There is no score in this file.")
            return box.read(names[0])
    except BadZipFile as e:
        raise ValueError("This file can't be opened.") from e


def from_musicxml(data, title):
    data = unzipped(data)
    if b"<!ENTITY" in data:
        raise ValueError("This file can't be opened.")
    try:
        root = ET.fromstring(data)
    except ET.ParseError as e:
        raise ValueError("This isn't a MusicXML file.") from e
    if root.tag != "score-partwise":
        raise ValueError("Save this score as partwise MusicXML, the usual kind, and try again.")
    said = {p.get("id"): label(text(p, "part-name")) for p in root.findall("part-list/score-part")}
    score = {
        "title": label(text(root, "work/work-title") or text(root, "movement-title")) or title,
        "composer": label(
            next((c.text or "" for c in root.iter("creator") if c.get("type") == "composer"), "")
        ),
    }
    over = {
        "keys": [],
        "meters": [],
        "sections": [],
        "signs": {},
        "chords": {},
        "texts": {},
        "tempos": [],
    }
    parts, bars = [], 1
    for number, staff in enumerate(root.findall("part")):
        voices, clef = {}, "auto"
        divisions, at, beats, unit = 1, 0, 4, 4
        first = number == 0
        measures = staff.findall("measure")[:BARS_MAX]
        bars = max(bars, len(measures))
        for b, measure in enumerate(measures):
            now = at
            longest = at
            sign = {"bar": b}
            for node in measure:
                if node.tag == "attributes":
                    divisions = float(text(node, "divisions", str(divisions)))
                    key, time = node.find("key"), node.find("time")
                    if key is not None and first and text(key, "fifths"):
                        fifths = max(-7, min(7, int(text(key, "fifths"))))
                        over["keys"].append(
                            {"bar": b, "fifths": fifths, "minor": text(key, "mode") == "minor"}
                        )
                    if time is not None and text(time, "beats").isdigit():
                        beats, unit = int(text(time, "beats")), int(text(time, "beat-type", "4"))
                        if first:
                            over["meters"].append({"bar": b, "beats": beats, "unit": unit})
                    shown = node.find("clef")
                    if shown is not None and b == 0:
                        found = (text(shown, "sign"), int(text(shown, "line", "0") or 0))
                        clef = next((name for name, c in CLEFS.items() if c == found), "auto")
                elif node.tag in ("backup", "forward"):
                    step = 4 * float(text(node, "duration", "0")) / divisions
                    now += step if node.tag == "forward" else -step
                elif node.tag == "note":
                    now = take(node, voices, now, divisions)
                    longest = max(longest, now)
                elif node.tag == "direction":
                    directed(node, over if first else None, voices, now, b, sign)
                elif node.tag == "harmony" and first:
                    late = 4 * float(text(node, "offset", "0")) / divisions
                    over["chords"][q(now + late)] = chord(node)
                elif node.tag == "barline":
                    lines(node, sign)
            if first and len(sign) > 1:
                over["signs"][b] = sign
            size = 16 * beats / unit
            if b == 0 and 0 < longest < size and measure.get("implicit") == "yes":
                score["pickup"] = size = q(longest)
            at = q(at + size)
        name = said.get(staff.get("id")) or f"Voice {number + 1}"
        for k, voice in enumerate(sorted(voices)):
            made = finished(
                voices[voice], name if k == 0 else f"{name} {k + 1}", clef if k == 0 else "auto"
            )
            if made["notes"] or k == 0:
                parts.append(made)
        if not voices:
            parts.append({"name": name, "clef": clef, "notes": []})
    score["bars"] = bars
    if over["tempos"]:
        score["bpm"] = max(45, min(200, over["tempos"][0]["bpm"]))
        score["tempos"] = (
            over["tempos"] if len(over["tempos"]) > 1 or over["tempos"][0].get("text") else []
        )
    score["signs"] = [over["signs"][b] for b in sorted(over["signs"])]
    # The usual says nothing.
    score["keys"] = [] if [k["fifths"] for k in over["keys"]] == [0] else over["keys"]
    score["meters"] = (
        [] if [(m["beats"], m["unit"]) for m in over["meters"]] == [(4, 4)] else over["meters"]
    )
    score["sections"] = over["sections"]
    total = Score(**score).total
    for of in ("chords", "texts"):
        score[of] = [
            {"at": t, "text": over[of][t]} for t in sorted(over[of]) if t < total and over[of][t]
        ]
    for part in parts:
        part["notes"] = [n for n in part["notes"] if n["start"] + n["length"] <= total + 1e-6]
    return Score(**score, parts=parts[:12])


def take(node, voices, now, divisions):
    """One `note` element, into its voice; the time after it."""
    voice = voices.setdefault(
        (text(node, "staff", "1"), text(node, "voice", "1")),
        {"notes": [], "tuplets": [], "grace": [], "spans": [], "open": {}},
    )
    pitch, length = pitch_of(node), 4 * float(text(node, "duration", "0")) / divisions
    if node.find("grace") is not None:
        if pitch is not None:
            voice["grace"].append(pitch)
        return now
    notes = voice["notes"]
    if node.find("chord") is not None:
        if notes and pitch is not None and pitch not in (notes[-1]["pitch"], *notes[-1]["chord"]):
            notes[-1]["chord"].append(pitch)
        return now
    modified = node.find("time-modification")
    for t in node.iter("tuplet"):
        if modified is not None and t.get("type") == "start":
            voice["tuplet"] = (
                now,
                int(text(modified, "actual-notes")),
                int(text(modified, "normal-notes")),
            )
        elif t.get("type") == "stop" and voice.get("tuplet"):
            start, n, m = voice.pop("tuplet")
            if 2 <= n <= 9 and m <= 8:
                voice["tuplets"].append(
                    {"start": q(start), "length": q(now + length - start), "n": n, "m": m}
                )
    if pitch is None:
        return now + length
    if (
        any(t.get("type") == "stop" for t in node.findall("tie"))
        and notes
        and notes[-1]["pitch"] == pitch
    ):
        notes[-1]["length"] = q(now + length - notes[-1]["start"])
        note = notes[-1]
    else:
        words = [""] * 8
        for lyric in node.findall("lyric"):
            number = lyric.get("number", "1")
            k = int(number) - 1 if number.isdigit() and 0 < int(number) < 9 else 0
            goes_on = text(lyric, "syllabic") in ("begin", "middle")
            words[k] = label(text(lyric, "text")) + ("-" if goes_on else "")
        while words and not words[-1]:
            words.pop()
        note = {
            "pitch": pitch,
            "start": q(now),
            "length": q(length),
            "chord": [],
            "marks": [],
            "word": words[0] if words else "",
        }
        note |= {"verses": words[1:], "grace": voice["grace"][-4:], "dynamic": voice.pop("dynamic", "")}
        voice["grace"] = []
        notes.append(note)
    for box in node.findall("notations"):
        for each in box.iter():
            if MARKS.get(each.tag) and MARKS[each.tag] not in note["marks"]:
                note["marks"].append(MARKS[each.tag])
            if each.tag in ("glissando", "slide") and each.get("type") == "start":
                note["marks"].append("slide")
            if each.tag == "slur":
                number = each.get("number", "1")
                if each.get("type") == "start":
                    voice["open"][number] = q(now)
                elif each.get("type") == "stop" and number in voice["open"]:
                    voice["spans"].append(
                        {"kind": "slur", "start": voice["open"].pop(number), "end": q(now + length)}
                    )
    return now + length


def directed(node, over, voices, now, b, sign):
    for box in node.findall("direction-type"):
        for each in box:
            if each.tag == "dynamics" and len(each) and each[0].tag in DYNAMICS:
                for voice in voices.values() or [
                    voices.setdefault(
                        ("1", "1"), {"notes": [], "tuplets": [], "grace": [], "spans": [], "open": {}}
                    )
                ]:
                    voice["dynamic"] = each[0].tag
            elif each.tag == "wedge" and voices:
                voice = next(iter(voices.values()))
                if each.get("type") in ("crescendo", "diminuendo"):
                    voice["open"]["wedge"] = (each.get("type"), q(now))
                elif "wedge" in voice["open"]:
                    kind, start = voice["open"].pop("wedge")
                    if now > start:
                        voice["spans"].append({"kind": kind, "start": start, "end": q(now)})
            elif over is None:
                continue
            elif (
                each.tag == "rehearsal"
                and each.text
                and not any(s["bar"] == b for s in over["sections"])
            ):
                over["sections"].append({"bar": b, "name": label(each.text)})
            elif each.tag in ("segno", "coda"):
                sign["mark"] = each.tag
            elif each.tag == "words" and each.text and label(each.text):
                words = label(each.text)
                jump = re.match(r"D\.?\s?([CS])\.?(?:\s+al\s+(Fine|Coda))?$", words, re.IGNORECASE)
                if jump:
                    sign["jump"] = f"D.{jump[1].upper()}." + (
                        f" al {jump[2].title()}" if jump[2] else ""
                    )
                elif words.lower() in ("fine", "to coda"):
                    sign["mark"] = words.lower()
                else:
                    over["texts"].setdefault(q(now), words)
    sound = node.find("sound")
    if over is not None and sound is not None and sound.get("tempo"):
        bpm = max(20, min(300, float(sound.get("tempo"))))
        if not any(t["bar"] == b for t in over["tempos"]):
            over["tempos"].append({"bar": b, "bpm": round(bpm, 1)})


def chord(node):
    alter = {"1": "#", "-1": "b", "0": "", "": ""}
    kind = node.find("kind")
    said = kind.get("text") if kind is not None else None
    if said is None and kind is not None:
        said = {
            "major": "",
            "minor": "m",
            "dominant": "7",
            "dominant-seventh": "7",
            "major-seventh": "maj7",
            "minor-seventh": "m7",
            "diminished": "dim",
            "augmented": "+",
            "half-diminished": "m7b5",
            "diminished-seventh": "dim7",
            "major-sixth": "6",
            "minor-sixth": "m6",
            "dominant-ninth": "9",
            "major-ninth": "maj9",
            "minor-ninth": "m9",
            "suspended-fourth": "sus4",
            "suspended-second": "sus2",
            "dominant-13th": "13",
        }.get((kind.text or "").strip(), "")
    root = text(node, "root/root-step") + alter.get(text(node, "root/root-alter"), "")
    bass = text(node, "bass/bass-step") + alter.get(text(node, "bass/bass-alter"), "")
    return label(root + (said or "") + ("/" + bass if bass else "")) if root else ""


def lines(node, sign):
    repeat, ending = node.find("repeat"), node.find("ending")
    if repeat is not None:
        if repeat.get("direction") == "forward":
            sign["start"] = True
        else:
            sign["end"] = min(9, int(repeat.get("times", "2")))
    if ending is not None and ending.get("type") == "start":
        sign["volta"] = [int(n) for n in re.findall(r"[1-9]", ending.get("number", "1"))]
    if text(node, "bar-style") == "light-light":
        sign["double"] = True


def finished(voice, name, clef):
    """A voice as a part: each note gives way to the next, as one voice sings."""
    notes = sorted(voice["notes"], key=lambda n: n["start"])
    kept = []
    for n in notes:
        if n["length"] <= 0:
            continue
        if kept and n["start"] < kept[-1]["start"] + kept[-1]["length"]:
            if n["start"] <= kept[-1]["start"]:
                kept[-1]["chord"] = sorted(
                    {*kept[-1]["chord"], n["pitch"], *n["chord"]} - {kept[-1]["pitch"]}
                )[:9]
                continue
            kept[-1]["length"] = q(n["start"] - kept[-1]["start"])
        kept.append(n)
    tuplets = []
    for t in sorted(voice["tuplets"], key=lambda t: t["start"]):
        if not tuplets or t["start"] >= tuplets[-1]["start"] + tuplets[-1]["length"]:
            tuplets.append(t)
    return {"name": name[:96], "clef": clef, "notes": kept, "tuplets": tuplets, "spans": voice["spans"]}


def from_midi(data, title):
    try:
        doc = mido.MidiFile(file=BytesIO(data))
    except (OSError, EOFError, ValueError, KeyError, IndexError) as e:
        raise ValueError("This isn't a MIDI file.") from e
    per = doc.ticks_per_beat / 4
    score, parts, end = {"title": title, "meters": []}, [], 0
    for track in doc.tracks:
        at, held, by_channel, name, words, sound = 0, {}, {}, "", {}, {}
        for m in track:
            at += m.time
            if m.type == "track_name":
                name = label(m.name)
            elif m.type == "set_tempo" and "bpm" not in score:
                score["bpm"] = round(max(45, min(200, mido.tempo2bpm(m.tempo))), 1)
            elif (
                m.type == "time_signature"
                and not score["meters"]
                and m.denominator in (2, 4, 8, 16)
                and m.numerator <= 16
            ):
                if (m.numerator, m.denominator) != (4, 4):
                    score["meters"] = [{"bar": 0, "beats": m.numerator, "unit": m.denominator}]
            elif m.type == "lyrics":
                words[at] = label(m.text)
            elif m.type == "program_change":
                sound[m.channel] = next((s for lo, hi, s in SOUNDING if lo <= m.program <= hi), "tine")
            elif m.type == "note_on" and m.velocity and m.channel != 9:
                held.setdefault((m.channel, m.note), at)
            elif m.type in ("note_on", "note_off") and (m.channel, m.note) in held:
                start = held.pop((m.channel, m.note))
                a, z = round(start / per), round(at / per)
                pitch = max(24, min(96, m.note))
                by_channel.setdefault(m.channel, []).append(
                    {
                        "pitch": pitch,
                        "start": a,
                        "length": max(1, z - a),
                        "chord": [],
                        "word": words.get(start, ""),
                    }
                )
        for channel, notes in by_channel.items():
            voice = {"notes": notes, "tuplets": [], "spans": []}
            made = finished(voice, name or f"Voice {len(parts) + 1}", "auto") | {
                "sound": sound.get(channel, "tine")
            }
            parts.append(made)
            end = max(end, *(n["start"] + n["length"] for n in made["notes"]))
    if not parts:
        raise ValueError("There are no notes in this file.")
    beats, unit = (
        (score["meters"][0]["beats"], score["meters"][0]["unit"]) if score["meters"] else (4, 4)
    )
    bars = -(-end // (16 * beats / unit))
    if bars > BARS_MAX:
        raise ValueError(f"A song is {BARS_MAX} bars at most.")
    return Score(**score, bars=max(1, int(bars)), parts=[Part(**p) for p in parts[:12]])
