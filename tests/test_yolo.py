"""The scores that songs are ordered with: a bar that doesn't add up is refused by the models."""

import json
import re

import pytest

import yolo


def lengths(bars):
    """How many sixteenths each bar holds."""
    found = []
    for bar in re.sub(r'"[^"]*"', "", bars).replace("\n", "").split("|")[:-1]:
        found.append(sum(int(n or 1) for n in re.findall(r"(?:[_^=]?[A-Ga-g][,']*|z)(\d*)-?", bar)))
    return found


def test_every_bar_is_full_with_ties_over_bars_and_chords():
    bars = yolo.voice([(3, 7, 66), (12, 10, 61)], 2, "F#m", [(0, "F#m7"), (8, "D"), (16, "E")])
    assert lengths(bars) == [16, 16]
    assert '"F#m7"z3F4-F-"D"F2' in bars
    assert "C4-|" in bars


def test_accidentals_last_a_bar():
    assert (
        yolo.voice([(0, 4, 60), (4, 4, 60), (8, 4, 61), (12, 4, 61), (16, 16, 60)], 2, "F#m")
        == "=C4C4^C4C4|=C16|\n"
    )


def test_octaves():
    assert yolo.voice([(0, 4, 48), (4, 4, 60), (8, 4, 72), (12, 4, 84)], 1, "C") == "C,4C4c4c'4|\n"


def test_words_and_notes_of_a_line():
    notes, words, bars = yolo.sung("moun-@F#4:4 tain@E4:4 / oh@C4:4 ~@D4:4")
    assert notes == [(0, 4, 66), (4, 4, 64), (8, 4, 60), (12, 4, 62)]
    assert (words, bars) == ("mountain\noh", 1)
    with pytest.raises(ValueError):
        yolo.sung("oh@C4:4")


def test_both_voices_have_the_same_bars():
    text = yolo.abc([("chorus", 6, [(0, 4, 60)], [(80, 16, 72)], [(0, "C")])], 91.2, "C")
    assert "Q:1/4=91" in text
    voices = re.split(r"V: (?:Vocal|Ins)\n", text)[1:]
    assert [len(lengths(v)) for v in voices] == [4, 4, 2, 2]


def test_a_song_is_paid_for_once(monkeypatch, tmp_path):
    (tmp_path / "key").write_text("k\n")
    monkeypatch.setattr(yolo, "KEY", tmp_path / "key")
    monkeypatch.setattr(yolo.time, "sleep", lambda _: None)
    orders = []

    def ask(url, body=None, headers=()):
        if body:
            orders.append(dict(headers)["Idempotency-Key"])
            return {"task_id": "t"}
        return {"status": "failed", "error": {"message": "no"}}

    monkeypatch.setattr(yolo, "_ask", ask)
    for _ in range(2):
        with pytest.raises(RuntimeError):
            yolo.ace(tmp_path / "a.mp3", "jazz", "la", "X:1", 40)
    assert len(orders) == 1
    assert json.loads((tmp_path / "a.ace.json").read_text())["task"] == "t"
