"""Exercise offline score and storage boundaries with isolated data."""

import xml.etree.ElementTree as ET
from io import BytesIO

import mido
import numpy as np
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from scipy.io import wavfile

import server
from listen import Sung, spoken_vowels, syllables
from notation import BAR, Clip, Note, Part, Score, Section, midi, render, score_xml, timeline
from vocals import RATE, draft, find_twins, on_grid, spoken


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
            events = list(timeline(p))
            assert sum(d for _, d, *_ in events) == 16
            assert sum(d for _, d, i, *_ in events if i == 0) == duration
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
