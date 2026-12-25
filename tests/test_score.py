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
from notation import Note, Part, Score, midi, render, score_xml, timeline
from vocals import RATE, draft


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
        Part(name="A", notes=[single(48, 14, 3)])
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
    monkeypatch.setattr(server, "STATE", tmp_path / "score.json")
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
