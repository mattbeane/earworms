"""Exercise offline score and storage boundaries with isolated data."""

import json
import subprocess
import time
import xml.etree.ElementTree as ET
from io import BytesIO

import mido
import numpy as np
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from scipy.io import wavfile

import server
from importers import from_musicxml
from listen import Sung, spoken_vowels, syllables
from notation import BAR, Clip, Note, Part, Score, Section, measures, midi, order, q, render, score_xml
from vocals import RATE, draft, evenly, find_twins, on_grid, spoken, sung


def single(pitch=60, start=0, length=4, word="tone"):
    return Note(start=start, length=length, pitch=pitch, word=word)


def tone():
    y = np.zeros(RATE * 2)
    t = np.arange(round(0.46 * RATE)) / RATE
    y[: len(t)] = 0.45 * np.sin(t * 2 * np.pi * 220)
    return y


def test_round_trip():
    lower = Part(name="Low", notes=[single(45, 3, 5, "<test> & go")])
    upper = Part(name="High", notes=[single()])
    score = Score(parts=[lower, upper])
    xml = ET.fromstring(score_xml(score))
    assert len(xml.findall("part")) == 2
    assert xml.findtext("part/measure/note/lyric/text") == "<test> & go"
    assert len(xml.findall("part/measure/note/tie")) == 2
    for bar in xml.findall("part/measure"):
        assert sum(int(el.text) for el in bar.findall("note/duration")) == 16
    svg = render(score)
    assert svg.count('data-index="0"') == 3
    assert "<test>" not in svg
    playback = mido.MidiFile(file=BytesIO(midi(score)))
    assert len(playback.tracks) == 2
    assert playback.length == pytest.approx(240 / score.bpm, abs=0.00001)
    assert [msg.note for msg in playback.tracks[0] if msg.type == "note_on"] == [45]


def test_empty_and_uneven():
    assert not render(Score())
    for start in range(16):
        for duration in range(1, 17 - start):
            p = Part(name="A", notes=[single(48, start, duration)])
            [events] = measures(p, Score(parts=[p]))
            assert sum(e.length for e in events) == 16
            assert sum(e.length for e in events if e.i == 0) == duration
    with pytest.raises(ValidationError):
        Part(name="A", notes=[single(), single()])
    with pytest.raises(ValidationError):
        Score(parts=[Part(name="A", notes=[single(48, 14, 3)])])
    with pytest.raises(ValidationError):
        Part(name="A", audio="../other.wav", notes=[])


def test_pitch():
    assert not draft(np.zeros(RATE), 120)
    notes = draft(tone(), 120)
    assert len(notes) == 1
    assert (notes[0].start, notes[0].pitch, notes[0].length) == (0, 57, 4)
    assert draft(tone(), 120, [single(50, 0, 4, "hey")]) == [single(57, 0, 4, "hey")]


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "HOME", tmp_path)
    monkeypatch.setattr(server, "INBOX", tmp_path / "inbox")
    monkeypatch.setattr(server, "VOICE_MEMOS", tmp_path / "memos")
    monkeypatch.setattr(server, "MODEL", tmp_path / "absent.bin")
    return TestClient(
        server.app, base_url=f"http://127.0.0.1:{server.PORT}", headers={"X-Earworms": "local"}
    )


def test_take_and_save(client):
    data = BytesIO()
    wavfile.write(data, RATE, np.int16(32767 * tone()))
    assert client.get("/api/takes").json() == []
    response = client.post("/api/capture", content=data.getvalue())
    assert response.status_code == 200, response.text
    item = response.json()[0]
    assert item["notes"][0]["pitch"] == 57
    assert client.get("/api/takes").json() == [item]
    assert client.get("/api/audio/" + item["audio"]).content.startswith(b"RIFF")
    base = client.get("/api/score").json()
    assert base["score"]["parts"] == []
    base["score"]["parts"].append({"name": "Test", "audio": item["audio"], "notes": item["notes"]})
    assert client.put("/api/score", json=base).status_code == 200
    assert client.put("/api/score", json=base).status_code == 409
    assert client.get("/api/download/mid").content.startswith(b"MThd")
    assert b"score-partwise" in client.get("/api/download/musicxml").content
    assert client.post("/api/capture", content=b"bad").status_code == 422


def test_restrict_client(client):
    assert client.get("/api/score", headers={"Host": "example.org"}).status_code == 403
    assert client.get("/api/score", headers={"Origin": "https://example.org"}).status_code == 403
    assert client.post("/api/capture", headers={"X-Earworms": "wrong"}).status_code == 403
    assert client.get("/api/audio/score.json").status_code == 404
    assert client.get("/.local/score.json").status_code == 404


def test_clef_selects_engraving_without_changing_pitch():
    score = Score(parts=[Part(name=str(i), notes=[single(50)]) for i in range(5)])
    assert all(p.display_clef() == "bass" for p in score.parts)
    sound = midi(score)
    clefs = ["treble", "alto", "tenor", "bass", "auto"]
    for part, key in zip(score.parts, clefs):
        part.clef = key
    assert midi(score) == sound
    xml = ET.fromstring(score_xml(score))
    assert [(c.findtext("sign"), c.findtext("line")) for c in xml.iter("clef")] == [
        ("G", "2"),
        ("C", "3"),
        ("C", "4"),
        ("F", "4"),
        ("F", "4"),
    ]
    staff = ET.fromstring(render(score))
    assert [g.get("data-clef") for g in staff.iter() if g.get("class") == "staff"] == [
        "treble",
        "alto",
        "tenor",
        "bass",
        "bass",
    ]
    with pytest.raises(ValidationError):
        Part(name="x", notes=[], clef="invalid")


def melody(bpm=96, bars=3):
    """Quarter notes up a scale, sung to a clock that isn't on zero: a memo with a second of room first."""
    beat = 60 / bpm
    y = np.zeros(round(RATE * (1 + bars * 4 * beat + 0.5)))
    pitches = [57, 59, 61, 62, 64, 66, 68, 69]
    for i in range(bars * 4):
        t = np.arange(round((beat - 0.08) * RATE)) / RATE
        at = round((1 + i * beat) * RATE)
        y[at : at + len(t)] = 0.4 * np.sin(t * 2 * np.pi * 440 * 2 ** ((pitches[i % 8] - 69) / 12))
    out = BytesIO()
    wavfile.write(out, RATE, np.int16(32767 * y))
    return out.getvalue()


def test_longer_songs_tie_over_barlines_and_mark_their_sections():
    held = Part(name="Voice 2", notes=[single(61, 12, 8, "hold"), single(61, 22, 2, "on")])
    score = Score(
        bars=3, parts=[held, Part(name="Low", notes=[])], sections=[Section(name="Chorus", bar=1)]
    )
    xml = ET.fromstring(score_xml(score))
    bars = xml.findall("part")[0].findall("measure")
    assert [sum(int(d.text) for d in b.findall("note/duration")) for b in bars] == [16, 16, 16]
    assert [t.get("type") for t in xml.iter("tie")] == ["start", "stop"]
    # The tied note keeps its sharp without a new sign. The next C sharp of that bar needs one.
    assert len(list(xml.iter("accidental"))) == 2
    assert bars[1].findtext("direction/direction-type/rehearsal") == "Chorus"
    assert len(list(xml.iter("bar-style"))) == 2
    svg = render(score)
    assert [svg.count(f'data-bar="{b}"') for b in range(3)] == [2, 2, 2]
    assert 'data-start="16"' in svg
    assert mido.MidiFile(file=BytesIO(midi(score))).length == pytest.approx(3 * 240 / 102, abs=0.0001)


def test_long_scores_break_across_pages():
    notes = [single(60 + i % 7, i * 2, 2, "la") for i in range(8 * 64)]
    svg = render(Score(bars=64, parts=[Part(name=str(i), notes=notes) for i in range(4)]))
    assert svg.count("</svg><svg") >= 1
    assert svg.count('data-index="511"') == 4


def test_old_scores_and_their_takes_open():
    name = "a" * 32 + ".wav"
    old = Score.model_validate(
        {"title": "Old", "bpm": 102, "parts": [{"name": "A", "audio": name, "notes": []}]}
    )
    assert (old.bars, old.parts[0].clips) == (1, [Clip(audio=name)])
    with pytest.raises(ValidationError):
        Score(parts=[Part(name="A", clips=[Clip(audio=name, at=1)], notes=[])])


def test_songs_versions_and_the_shelf(client):
    first = client.get("/api/score").json()
    first["score"].update(
        title="First", parts=[{"name": "A", "notes": [{"pitch": 60, "start": 0, "length": 4}]}]
    )
    assert client.put("/api/score", json=first).status_code == 200
    other = client.post("/api/songs", json={"title": "Other"}).json()["song"]
    version = client.post("/api/songs", json={"title": "First, bossa", "version_of": "main"}).json()
    assert version["version_of"] == "main"
    where = {"song": version["song"]}
    copy = client.get("/api/score", params=where).json()
    assert copy["score"]["parts"][0]["notes"][0]["pitch"] == 60
    copy["score"]["parts"][0]["notes"][0]["pitch"] = 61
    assert client.put("/api/score", params=where, json=copy).status_code == 200
    assert client.get("/api/score").json()["score"]["parts"][0]["notes"][0]["pitch"] == 60
    client.post(f"/api/songs/{other}/shelf", json={"shelved": True})
    assert {r["song"]: r["shelved"] for r in client.get("/api/songs").json()} == {
        "main": False,
        other: True,
        version["song"]: False,
    }
    for bad in ["0" * 12, "../main", ".."]:
        assert client.get("/api/score", params={"song": bad}).status_code == 404


def test_import_drafts_a_song_and_keeps_the_recording(client, tmp_path):
    data = melody()
    made = client.post("/api/import", params={"name": "Bridge idea.m4a"}, content=data).json()
    assert (made["title"], made["known"]) == ("Bridge idea", False)
    assert made["bpm"] == pytest.approx(96, abs=1.5)
    where = {"song": made["song"]}
    song = client.get("/api/score", params=where).json()
    notes = song["score"]["parts"][0]["notes"]
    assert [n["pitch"] for n in notes[:8]] == [57, 59, 61, 62, 64, 66, 68, 69]
    assert [n["start"] for n in notes] == list(range(0, 48, 4))
    clip = song["score"]["parts"][0]["clips"][0]
    assert clip["bars"] == song["score"]["bars"]
    # The clip starts on the downbeat, a second into the recording.
    rate, sound = wavfile.read(tmp_path / clip["audio"])
    assert abs(np.flatnonzero(abs(sound) > 1000)[0]) < 0.06 * rate
    assert (tmp_path / "songs" / made["song"] / "source.m4a").read_bytes() == data
    assert client.post("/api/import", content=data).json()["known"]
    assert len(client.get("/api/songs").json()) == 1
    half = {"revision": song["revision"], "bpm": 48}
    slow = client.post(f"/api/songs/{made['song']}/redraft", json=half).json()
    assert slow["score"]["bpm"] == pytest.approx(48, abs=1)
    assert [n["start"] for n in slow["score"]["parts"][0]["notes"][:4]] == [0, 2, 4, 6]
    assert client.post(f"/api/songs/{made['song']}/redraft", json=half).status_code == 409


def test_pickup_puts_the_first_full_bar_after_it():
    notes = [Sung(0.5 + i * 0.5, 0.95 + i * 0.5, 60) for i in range(9)]
    _, _, _, placed = on_grid(notes, 120, pickup=4)
    assert [n.start for n in placed[:3]] == [BAR - 4, BAR, BAR + 4]


def test_inbox(client, tmp_path):
    listed = client.get("/api/waiting").json()
    assert listed["places"] == {"inbox": "missing", "voice_memos": "missing"}
    (tmp_path / "inbox").mkdir()
    (tmp_path / "memos").mkdir()
    file = tmp_path / "inbox" / "20260114 093012-6F0A41B2.wav"
    file.write_bytes(melody())
    (tmp_path / "inbox" / "notes.txt").write_text("no")
    (tmp_path / "memos").chmod(0)
    try:
        listed = client.get("/api/waiting").json()
    finally:
        (tmp_path / "memos").chmod(0o700)
    assert listed["places"] == {"inbox": "ready", "voice_memos": "blocked"}
    [item] = listed["waiting"]
    made = client.post(f"/api/waiting/{item['id']}/import").json()
    assert made["title"] == "Memo 2026-01-14 09:30"
    assert client.get("/api/waiting").json()["waiting"] == []
    assert file.is_file()
    assert client.post("/api/waiting/0000/import").status_code == 404


def test_takes_are_as_long_as_the_song(client):
    base = client.get("/api/score").json()
    base["score"].update(bars=2, bpm=120)
    assert client.put("/api/score", json=base).status_code == 200
    out = BytesIO()
    wavfile.write(out, RATE, np.int16(32767 * np.concatenate([tone(), tone(), tone(), tone()])))
    found = client.post("/api/capture", params={"bars": 2}, content=out.getvalue()).json()
    assert [(t["bars"], [n["start"] for n in t["notes"]]) for t in found] == [
        (2, [0, 16]),
        (2, [0, 16]),
    ]


def test_syllables():
    split = lambda word: [text for text, _ in syllables(word)]
    assert split("report") == ["re-", "port"]
    assert len(split("reality")) == 4
    assert split("edge") == ["edge"]
    assert len(split("everything")) == 3
    assert split("Don’t") == ["Don’t"]
    # One no dictionary has.
    assert split("poury") == ["pou-", "ry"]
    assert spoken_vowels("shh") == [0]
    assert spoken("It's hot (humming) *singing* [Music] nuh-uh, 9") == ["It's", "hot", "nuh", "uh"]


# When each syllable starts in two real recordings, and where it belongs.
COUCH = [0.08, 0.40, 0.68, 0.92, 1.14]
REPORT = [
    [0.06, 0.38, 0.56, 0.70, 1.04, 2.02, 2.20, 2.32, 2.70],
    [5.36, 5.68, 5.86, 6.00, 6.36, 7.30, 7.46, 7.60, 7.98],
    [10.56, 10.84, 11.02, 11.16, 11.52, 12.44, 12.62, 12.76, 13.14],
]


def test_tempo_of_a_short_line():
    notes = [Sung(a, a + 0.1, 57, w) for a, w in zip(COUCH, ["Don't", "shit", "on", "the", "couch"])]
    bpm, _, _, placed = on_grid(notes)
    assert bpm == pytest.approx(102, abs=3)
    assert [n.start for n in placed] == [0, 2, 4, 6, 7]


def test_a_line_sung_again_keeps_its_rhythm():
    words = ["It's", "just", "a", "re-", "port", "from", "the", "edge", "of"]
    notes = [Sung(a, a + 0.08, 57, w) for line in REPORT for a, w in zip(line, words)]
    assert find_twins(notes) == {i: i - 9 if i < 18 else i - 18 for i in range(9, 27)}
    bpm, _, _, placed = on_grid(notes)
    assert bpm == pytest.approx(91.4, abs=1)
    starts = [n.start for n in placed]
    assert starts[9:18] == [s + 32 for s in starts[:9]]
    assert starts[18:] == [s + 64 for s in starts[:9]]


def test_syllables_are_engraved_as_one_word():
    notes = [single(60, i * 4, 4, w) for i, w in enumerate(["re-", "a-", "ty", "bites"])]
    xml = ET.fromstring(score_xml(Score(parts=[Part(name="A", notes=notes)])))
    lyrics = [(e.findtext("syllabic"), e.findtext("text")) for e in xml.iter("lyric")]
    assert lyrics == [("begin", "re"), ("middle", "a"), ("end", "ty"), ("single", "bites")]


LOCAL = server.ROOT / ".local"
TAKE = LOCAL / "original.wav"


@pytest.mark.skipif(
    not (TAKE.is_file() and (LOCAL / "aligner.pt").is_file()),
    reason="needs a recording and the models, which stay on the singer's machine",
)
def test_hears_a_real_recording():
    """Two lines sung an octave apart, against the notes of the first score, kept in as-sung.json."""
    from vocals import decode, sung

    notes = sung(
        decode(TAKE.read_bytes()),
        "Don't shit on the couch. Don't shit on the couch.",
        LOCAL / "aligner.pt",
    )
    heard = [(n.word, n.pitch) for n in notes if n.word]
    words = ["Don't", "shit", "on", "the", "couch"]
    assert heard == list(zip(words * 2, [44, 45, 44, 44, 42, 38, 40, 39, 39, 37]))


def test_a_recording_can_lie_later_than_its_bars():
    clip = Clip(audio="a" * 32 + ".wav", bars=2, offset=2)
    assert Clip.model_validate_json(clip.model_dump_json()).offset == 2
    # Songs from before recordings could move.
    assert Clip.model_validate({"audio": "a" * 32 + ".wav"}).offset == 0


def test_only_pages_of_this_computer_may_frame_it(client):
    policy = client.get("/").headers["Content-Security-Policy"]
    ancestors = policy.split("frame-ancestors ")[1].split(";")[0].split()
    assert "'self'" in ancestors and "http://127.0.0.1:*" in ancestors
    assert all(a == "'self'" or "127.0.0.1" in a or "localhost" in a for a in ancestors)


def everything():
    """A score with one of each thing a score can hold."""
    third = 4 / 3
    lead = [
        Note(pitch=63, start=0, length=third, word="Oh"),
        Note(pitch=65, start=third, length=third),
        Note(pitch=67, start=2 * third, length=third),
        Note(pitch=68, start=4, length=3, chord=[72, 75], marks=["accent", "fermata"], dynamic="f"),
        Note(pitch=66, start=7, length=0.5, spell="sharp"),
        Note(pitch=66, start=7.5, length=0.5),
        Note(pitch=70, start=8, length=8, grace=[69], marks=["trill"], word="one", verses=["two"]),
        Note(pitch=60, start=20, length=6),
        Note(pitch=62, start=28, length=4, marks=["slide"]),
        Note(pitch=64, start=32, length=2, marks=["staccato"]),
    ]
    spans = [("slur", 4, 8), ("crescendo", 8, 16), ("8va", 20, 28)]
    part = Part(
        name="Lead",
        notes=lead,
        tuplets=[{"start": 0, "length": 4, "n": 3, "m": 2}],
        spans=[{"kind": k, "start": a, "end": b} for k, a, b in spans],
    )
    return Score(
        title="All of it",
        composer="M. Beane",
        bpm=100,
        bars=6,
        pickup=4,
        swing=67,
        keys=[{"bar": 0, "fifths": -3}, {"bar": 4, "fifths": 2}],
        meters=[{"bar": 0, "beats": 4, "unit": 4}, {"bar": 2, "beats": 6, "unit": 8}],
        tempos=[{"bar": 0, "bpm": 100, "text": "Slow"}, {"bar": 4, "bpm": 140}],
        sections=[{"bar": 1, "name": "A"}],
        chords=[
            {"at": 4, "text": "Ebmaj7"},
            {"at": 8, "text": "Cm7b5/G"},
            {"at": 12, "text": "F13#11"},
        ],
        texts=[{"at": 6, "text": "like a cat"}],
        signs=[
            {"bar": 1, "start": True},
            {"bar": 2, "volta": [1], "end": 2},
            {"bar": 3, "volta": [2], "double": True},
            {"bar": 4, "line": True},
        ],
        parts=[
            part,
            Part(name="Bass", clef="bass", notes=[single(41, 4, 8)], sound="bass", volume=0.5),
        ],
    )


def test_times_are_the_same_number_however_they_are_reached():
    assert q(4 / 3 + 4 / 3 + 4 / 3) == 4 and isinstance(q(4.0), int)
    assert q(0.1 + 0.2) == q(0.3)
    note = Note(pitch=60, start=8 / 3, length=4 / 3)
    assert Note.model_validate_json(note.model_dump_json()) == note


def test_everything_is_engraved_and_marked():
    score = everything()
    assert score.starts() == [0, 4, 20, 32, 44, 56, 68]
    staff = ET.fromstring("<x>" + render(score) + "</x>")
    drawn = [g for g in staff.iter() if g.get("class") == "note" and g.get("data-part") == "0"]
    assert {int(g.get("data-index")) for g in drawn} == set(range(len(score.parts[0].notes)))
    # Three heads of a chord, one note.
    assert sum(g.get("data-index") == "3" for g in drawn) == 3
    assert [g.get("data-from") for g in staff.iter() if g.get("class") == "staff"][::2] == [
        str(s) for s in score.starts()[:-1]
    ]
    # What says nothing isn't kept.
    assert set(Score(parts=[Part(name="A", notes=[single()])]).model_dump()) == {
        *["title", "bpm", "bars", "sections", "parts"]
    }


def test_bars_add_up_in_every_meter():
    for beats, unit in [(4, 4), (3, 4), (2, 2), (6, 8), (5, 8), (7, 8), (12, 8), (5, 4), (3, 16)]:
        size = 16 * beats / unit
        score = Score(
            bars=3,
            meters=[{"bar": 0, "beats": beats, "unit": unit}],
            parts=[
                Part(
                    name="A",
                    notes=[
                        Note(pitch=60, start=0.5, length=size),
                        Note(pitch=62, start=2 * size - 1, length=2),
                    ],
                )
            ],
        )
        for events in measures(score.parts[0], score):
            assert sum(e.length for e in events) == pytest.approx(size)
        assert render(score)


def test_keys_spell_their_notes():
    def written(fifths, *pitches, spell=""):
        notes = [Note(pitch=p, start=4 * i, length=4, spell=spell) for i, p in enumerate(pitches)]
        xml = ET.fromstring(
            score_xml(Score(keys=[{"bar": 0, "fifths": fifths}], parts=[Part(name="A", notes=notes)]))
        )
        signs = {None: "", "1": "#", "-1": "b"}
        return [
            n.findtext("pitch/step")
            + signs[n.findtext("pitch/alter")]
            + (n.findtext("accidental") or " ")[0].strip()
            for n in xml.iter("note")
            if n.find("pitch") is not None
        ]

    assert written(-3, 63, 68, 70, 66) == ["Eb", "Ab", "Bb", "Gbf"]
    assert written(2, 66, 61, 65, 66) == ["F#", "C#", "Fn", "F#s"]
    assert written(0, 66, 66, 65, spell="flat") == ["Gbf", "Gb", "F"]


def test_repeats_endings_and_jumps_are_followed():
    def heard(bars, **signs):
        return order(
            Score(bars=bars, signs=[{"bar": int(b[1:]), **s} for b, s in sorted(signs.items())])
        )

    assert heard(3) == [0, 1, 2]
    assert heard(3, b1={"start": True, "end": 3}) == [0, 1, 1, 1, 2]
    assert heard(4, b0={"end": 2}, b1={"start": True}, b2={"end": 2}) == [0, 0, 1, 2, 1, 2, 3]
    endings = {"b0": {"start": True}, "b1": {"volta": [1], "end": 2}, "b2": {"volta": [2]}}
    assert heard(4, **endings) == [0, 1, 0, 2, 3]
    assert heard(4, **endings, b3={"jump": "D.C."}) == [0, 1, 0, 2, 3, 0, 2, 3]
    assert heard(3, b0={"mark": "fine"}, b2={"jump": "D.C. al Fine"}) == [0, 1, 2, 0]
    coda = {
        "b1": {"mark": "segno"},
        "b2": {"mark": "to coda"},
        "b3": {"jump": "D.S. al Coda"},
        "b4": {"mark": "coda"},
    }
    assert heard(5, **coda) == [0, 1, 2, 3, 1, 2, 4]


def test_a_score_survives_musicxml_and_back():
    score = everything()
    back = from_musicxml(score_xml(score), "x")
    assert (back.title, back.composer, back.bars, back.pickup) == ("All of it", "M. Beane", 6, 4)
    assert back.keys == score.keys and back.meters == score.meters and back.sections == score.sections
    assert back.chords == score.chords
    assert [s.model_dump(exclude={"line"}) for s in back.signs] == [
        s.model_dump(exclude={"line"}) for s in score.signs[:3]
    ]
    lead, was = back.parts[0], score.parts[0]
    assert [(n.pitch, n.start, n.length, n.word, n.verses) for n in lead.notes] == [
        (n.pitch, n.start, n.length, n.word, n.verses) for n in was.notes
    ]
    assert lead.notes[3].chord == [72, 75] and lead.notes[6].grace == [69]
    assert [set(n.marks) for n in lead.notes] == [set(n.marks) for n in was.notes]
    assert lead.notes[3].dynamic == "f" and lead.tuplets == was.tuplets
    assert [s for s in lead.spans if s.kind == "slur"] == was.spans[:1]


def test_midi_plays_repeats_out_and_comes_back(client):
    notes = [single(60, 0, 4), single(64, 4, 8), single(67, 16, 16)]
    score = Score(bars=2, bpm=90, signs=[{"bar": 0, "end": 2}], parts=[Part(name="Lead", notes=notes)])
    data = midi(score)
    made = client.post("/api/import", params={"name": "Riff.mid"}, content=data).json()
    assert (made["title"], made["bpm"], made["bars"]) == ("Riff", 90, 3)
    back = client.get("/api/score", params={"song": made["song"]}).json()["score"]["parts"][0]
    assert [(n["pitch"], n["start"], n["length"]) for n in back["notes"]] == [
        *[(60, 0, 4), (64, 4, 8), (60, 16, 4), (64, 20, 8), (67, 32, 16)]
    ]
    assert client.post("/api/import", params={"name": "x.mid"}, content=b"no").status_code == 422
    assert (
        client.post("/api/import", params={"name": "x.musicxml"}, content=b"<no/>").status_code == 422
    )


def test_a_take_is_as_long_as_the_song_in_its_meter(client):
    base = client.get("/api/score").json()
    base["score"].update(bars=2, bpm=120, meters=[{"bar": 0, "beats": 3, "unit": 4}])
    assert client.put("/api/score", json=base).status_code == 200
    out = BytesIO()
    wavfile.write(out, RATE, np.int16(32767 * np.concatenate([tone(), tone()])))
    [take] = client.post("/api/capture", params={"bars": 1}, content=out.getvalue()).json()
    assert take["bars"] == 1.5


@pytest.mark.parametrize("seed", range(1, 7))
def test_any_edit_is_a_song(seed):
    """The page's edits, a random row of them: what each leaves is a score that the engine takes and engraves."""
    made = subprocess.run(
        ["node", "tests/fuzz.mjs", str(seed)],
        cwd=server.ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert made.returncode == 0, made.stderr[-3000:]
    for k, each in enumerate(json.loads(made.stdout)):
        try:
            score = Score.model_validate(each["score"])
            assert order(score) == each["order"]
            size = sum(e.length for part in score.parts for bar in measures(part, score) for e in bar)
            assert size == pytest.approx(score.total * len(score.parts))
            if k % 5 == 0:
                render(score)
        except Exception as e:
            raise AssertionError(f"{each['did']}\n{json.dumps(each['score'])}") from e


def test_the_sound_check_keeps_what_was_heard(client, tmp_path):
    said = {"said": {"A": {"heard": "late"}}, "browser": "x"}
    assert client.post("/api/sound-check", json=said).status_code == 200
    assert json.loads((tmp_path / "sound-check.json").read_text())["said"] == said["said"]
    assert client.post("/api/sound-check", content=b"[").status_code == 422


def test_full_songs_over_http(client, tmp_path, monkeypatch):
    from test_fullsong import BRIDGE, WHOLE, Pretend, heard, song

    made = client.post("/api/songs", json={"title": "Hook"}).json()["song"]
    base = client.get(f"/api/score?song={made}").json()
    put = client.put(f"/api/score?song={made}", json={**base, "score": song().model_dump()})
    assert put.status_code == 200, put.text
    monkeypatch.setattr(server.full_songs, "model", Pretend())
    monkeypatch.setattr(server.full_songs, "idle", 0.05)
    monkeypatch.setattr(
        server.full_songs,
        "listen",
        lambda path: heard(server.full_songs.get(path.parent.parent, path.stem)),
    )
    at = f"/api/songs/{made}/full"
    option = {"name": "Jazz", "style": "jazz trio", "key": "F#m", "bpm": 90, "parts": [WHOLE, BRIDGE]}
    refused = client.post(at, json={"options": [{**option, "parts": [{"name": "V", "use": "Q1"}]}]})
    assert (refused.status_code, "no part Q1" in refused.json()["detail"]) == (422, True)
    assert client.post(at, json={"options": [option]}).json()["made"] == ["A"]
    for _ in range(300):
        [now] = client.get(at).json()["options"]
        if now["status"] == "ready":
            break
        time.sleep(0.02)
    assert (now["status"], [p["part"] for p in now["parts"]]) == ("ready", ["A1", "A2"])
    assert client.get(f"{at}/A/anything.mp3").content.startswith(b"ID3")
    client.put(f"{at}/A", json={"rating": "share"})
    rated = client.put(f"{at}/A", json={"note": "the bridge!"}).json()["options"][0]
    assert (rated["rating"], rated["note"]) == ("share", "the bridge!")
    version = client.post(f"/api/songs/{made}/full-staff/A", json={}).json()
    assert (version["title"], version["version_of"], version["bars"]) == ("T (A)", made, 10)
    assert client.delete(f"{at}/A").json()["options"] == []
    assert client.get(f"{at}/A/x.mp3").status_code == 404


def scat(line, pulse=0.28, breath=0.2, lean=0.0):
    """Sung nonsense: each `(pitch, eighths)` a new vowel on an unbroken voice, `None` a breath of any length."""
    out, phase = [np.zeros(int(RATE * 0.3))], 0.0
    for k, (pitch, eighths) in enumerate(line):
        n = int(RATE * (eighths * pulse + (breath if pitch is None else 0)))
        if pitch is None:
            out.append(np.zeros(n))
            continue
        t = np.arange(n) / RATE
        # Scooped into from below, as people do.
        f = 440 * 2 ** ((pitch + lean - 69 - 1.5 * np.exp(-t / 0.025)) / 12)
        turn = phase + 2 * np.pi * np.cumsum(f) / RATE
        phase = turn[-1]
        # "n" for a moment, then one vowel or another.
        open_ = 1 / (1 + np.exp(-(t - 0.045) / 0.006))
        formants = [(700, 1200), (450, 900)][k % 2]
        sound = sum(
            np.sin(h * turn)
            * (0.3 / h if h < 3 else open_ * sum(np.exp(-(((h * f - c) / 160) ** 2)) for c in formants))
            for h in range(1, 14)
        )
        out.append(sound)
    y = np.concatenate([*out, np.zeros(int(RATE * 0.3))])
    y += np.random.default_rng(0).normal(0, 0.003, len(y))
    return (0.5 * y / np.max(abs(y))).astype(np.float32)


def test_scat_is_heard_in_even_eighths():
    phrase = [(47, 1), (51, 1), (51, 1), (51, 1), (52, 1), (52, 1), (50, 1), (46, 1)]
    answer = [(54, 1), (55, 2), (53, 1), (50, 1), (48, 1), (46, 1)]
    # A breath that is no number of beats, and a singer a third of a semitone flat.
    line = [*phrase, (None, 1), *answer, (None, 1), *phrase, (None, 1), *answer]
    y = scat(line, lean=-0.33)
    bpm, _, _, placed = on_grid(sung(y), beat=evenly(y))
    assert abs(bpm - 107) < 5
    assert [n.pitch for n in placed] == [p for p, _ in line if p]
    assert np.mean([n.start % 2 == 0 for n in placed]) > 0.9
    # Four on one pitch are four notes.
    starts = [n.start for n in placed[:8]]
    assert starts == list(range(starts[0], starts[0] + 16, 2))
