"""Full songs: the score a model reads, options made from each other's parts, and the queue that makes them, with a model that isn't there."""

import re
import threading
import time

import numpy as np
import pytest

from fullsong import Ask, Flash, Refused, Shelf, abc, compose, kept, lyrics, staff
from notation import Note, Part, Score, Text, render

HOOK = [
    (2, 2, 54, "It's"),
    (4, 2, 54, "re-"),
    (6, 2, 49, "al"),
    (16, 4, 42, ""),
    (24, 2, 47, "oh"),
    (32, 4, 40, ""),
]


def song(**more):
    notes = [Note(start=a, length=b, pitch=c, word=w) for a, b, c, w in HOOK]
    return Score(title="T", bpm=90, bars=4, parts=[Part(name="Me", notes=notes)], **more)


def ask(*parts, key="F#m", bpm=90, name="One"):
    return Ask(name=name, style="jazz trio", key=key, bpm=bpm, parts=list(parts))


WHOLE = {"name": "Chorus", "song": {"from_bar": 1, "times": 2}, "chords": "F#m7 | Bm7 C#7:12"}
BRIDGE = {"name": "Bridge", "bars": 2, "sing": "Hey@F#4:4 z:4 you@A4:20", "chords": "D | E"}


def lengths(text):
    return [
        sum(int(n or 1) for n in re.findall(r"(?:[_^=]?[A-Ga-g][,']*|z)(\d*)-?", bar))
        for bar in re.sub(r'"[^"]*"', "", text).split("|")[:-1]
    ]


def scored(option):
    return re.findall(r"V: (Vocal|Ins)\n(.*)", abc(option))


def test_every_bar_is_full_and_both_voices_have_as_many():
    option = compose(ask(WHOLE, BRIDGE), song(), {}, "A")
    voices = scored(option)
    assert all(n == 16 for _, text in voices for n in lengths(text))
    bars = {v: sum(len(lengths(t)) for w, t in voices if w == v) for v in ("Vocal", "Ins")}
    assert bars == {"Vocal": 10, "Ins": 10}
    assert '"D"F4z4A8-|"E"A12' in abc(option)


def test_the_song_goes_in_as_it_stands():
    option = compose(ask(WHOLE), song(), {}, "A")
    first = option.pieces[0]
    assert [(n.start, n.length, n.pitch) for n in first.sung[:5]] == [
        (a, b, c + 12) for a, b, c, _ in HOOK[:5]
    ]
    # What comes after the last word's bar is an instrument's.
    assert (first.answer[0].start, first.answer[0].pitch) == (32, 52)
    assert (first.bars, len(first.sung)) == (8, 10)
    assert lyrics(option) == "[Chorus]\nIt's real\noh\nIt's real\noh"


def test_a_part_goes_into_another_option_in_its_key_and_tempo():
    first = compose(ask(WHOLE, BRIDGE), song(), {}, "A")
    second = compose(
        ask({"name": "Middle", "use": "A2"}, WHOLE, key="Gm", bpm=120, name="Two"),
        song(),
        {"A": first},
        "B",
    )
    middle = second.pieces[0]
    assert [n.pitch for n in middle.sung] == [67, 70]
    assert [name for _, name in middle.chords] == ["Eb", "F"]
    assert middle.source == "A2"
    assert "_" not in abc(second).split("% middle")[1].split("V: Ins")[0].replace('"', "")
    assert first.pieces[1].key == "F#m"


def test_words_that_the_syllables_dont_spell():
    option = compose(ask({**WHOLE, "words": "It's really / oh"}), song(), {}, "A")
    assert lyrics(option) == "[Chorus]\nIt's really\noh"


def test_flats_and_accidentals_last_a_bar():
    part = {"name": "V", "bars": 2, "sing": "a@Eb4:4 b@E4:4 c@E4:8 d@E4:16"}
    text = scored(compose(ask(part, WHOLE, key="Gm"), song(), {}, "A"))[0][1]
    assert text == "E4=E4E8|=E16|"


@pytest.mark.parametrize(
    ("part", "said"),
    [
        ({"name": "V", "bars": 1, "sing": "a@C4:20"}, "1.25 bars of notes"),
        ({"name": "V", "bars": 1, "sing": "a@H4:2"}, "no pitch"),
        ({"name": "V", "bars": 1, "sing": "a@C4"}, "needs a length"),
        ({"name": "V", "bars": 1, "chords": "nope"}, "no chord symbol"),
        ({"name": "V", "bars": 1, "chords": "C | D"}, "2 bars of chords"),
        ({"name": "V", "bars": 1}, "no notes and no chords"),
        ({"name": "V", "sing": "a@C4:2"}, "how many bars"),
        ({"name": "V", "use": "Z1"}, "no part Z1"),
        ({"name": "V", "song": {"from_bar": 4}, "bars": 3}, "has 4 bars"),
        ({"name": "V", "song": {"from_bar": 1, "voice": 3}}, "no voice 3"),
    ],
)
def test_what_cant_be_scored_says_why(part, said):
    with pytest.raises(ValueError, match=said):
        compose(ask(part, WHOLE), song(), {}, "A")


def test_there_is_no_key_of_that_name():
    with pytest.raises(ValueError, match="no key of Fbm"):
        compose(ask(WHOLE, key="Fbm"), song(), {}, "A")


def test_an_option_goes_on_the_staff():
    option = compose(ask(WHOLE, BRIDGE), song(chords=[Text(at=0, text="A")]), {}, "A")
    score = staff(option, "T (A)")
    assert [(s.name, s.bar) for s in score.sections] == [("Chorus", 0), ("Bridge", 8)]
    assert [p.name for p in score.parts] == ["Voice", "Answer"]
    assert score.parts[0].notes[-1].start == 8 * 16 + 8
    assert score.key(0).fifths == 3
    assert "<svg" in render(score)


def heard(option, wrong=False):
    """A singer who does as told, or sings one note."""
    times = np.arange(0, option.seconds, 0.016)
    pitch, sure = np.zeros(len(times)), np.zeros(len(times))
    for p, at in zip(option.pieces, option.starts(), strict=True):
        for n in p.sung:
            a = at + n.start * 15 / option.bpm
            inside = (times >= a) & (times < a + n.length * 15 / option.bpm)
            pitch[inside], sure[inside] = 60 if wrong else n.pitch - 12, 1
    return times, pitch, sure


def test_a_kept_tune_is_told_from_a_lost_one():
    option = compose(ask(WHOLE, BRIDGE), song(), {}, "A")
    real, chance = kept(option, *heard(option))
    assert real > 90
    assert chance < 60
    real, chance = kept(option, *heard(option, wrong=True))
    assert real <= chance


class Pretend(Flash):
    """Makes a song in two looks, and waits before the second while `hold` is clear."""

    program = "acemusic"

    def __init__(self):
        super().__init__()
        self.begun, self.stopped, self.rested = [], [], 0
        self.hold = threading.Event()
        self.hold.set()
        self.fail = False

    def wake(self):
        if self.fail:
            raise Refused("No memory left.")

    def begin(self, option):
        self.begun.append((option.id, option.seed))
        return f"s{len(self.begun)}"

    def follow(self, session, since):
        if session in self.stopped:
            return {"events": [], "status": "stopped"}
        if not since:
            return {
                "events": [{"seq": 1, "event": "audio", "end": 480000, "sample_rate": 48000}],
                "status": "running",
            }
        return {"events": [], "status": "complete" if self.hold.is_set() else "running"}

    def fetch(self, session, path):
        path.write_bytes(b"ID3" + session.encode())

    def stop(self, session):
        self.stopped.append(session)

    def rest(self):
        self.rested += 1


@pytest.fixture
def shelf(tmp_path):
    return Shelf(lambda: [tmp_path], lambda path: heard_now[0], Pretend(), idle=0.05, pause=0.01)


heard_now = [None]


def until(check):
    for _ in range(500):
        if check():
            return
        time.sleep(0.01)
    raise AssertionError("It never came to that")


def test_options_are_made_one_after_another(shelf, tmp_path):
    heard_now[0] = heard(compose(ask(WHOLE), song(), {}, "A"))
    made = shelf.order(tmp_path, song(), [ask(WHOLE), ask({"name": "Again", "use": "A1"}, name="Two")])
    assert [o.id for o in made] == ["A", "B"]
    until(lambda: [o.status for o in shelf.all(tmp_path)] == ["ready", "ready"])
    assert (tmp_path / "full/B.mp3").read_bytes() == b"ID3s2"
    assert shelf.get(tmp_path, "A").kept > 90
    until(lambda: shelf.model.rested)
    # A letter is never used twice, and the thread starts again.
    shelf.remove(tmp_path, "B")
    assert shelf.order(tmp_path, song(), [ask(WHOLE)])[0].id == "C"
    until(lambda: shelf.get(tmp_path, "C").status == "ready")


def test_a_lost_tune_is_tried_once_more(shelf, tmp_path):
    heard_now[0] = heard(compose(ask(WHOLE), song(), {}, "A"), wrong=True)
    shelf.order(tmp_path, song(), [ask(WHOLE)])
    until(lambda: shelf.get(tmp_path, "A").status == "ready")
    assert shelf.model.begun == [("A", 7), ("A", 8)]


def test_stopping_and_making_again(shelf, tmp_path):
    heard_now[0] = heard(compose(ask(WHOLE), song(), {}, "A"))
    shelf.model.hold.clear()
    shelf.order(tmp_path, song(), [ask(WHOLE)])
    until(lambda: shelf.get(tmp_path, "A").progress > 0)
    state = shelf.state(tmp_path)["options"][0]
    assert state["left"] > 0
    shelf.stop(tmp_path, "A")
    until(lambda: "s1" in shelf.model.stopped)
    assert shelf.get(tmp_path, "A").status == "stopped"
    shelf.model.hold.set()
    shelf.again(tmp_path, "A")
    until(lambda: shelf.get(tmp_path, "A").status == "ready")
    # One that worked keeps its place: another take is another option.
    shelf.change(tmp_path, "A", rating="share")
    assert shelf.again(tmp_path, "A").id == "B"
    until(lambda: shelf.get(tmp_path, "B").status == "ready")
    first, second = shelf.all(tmp_path)
    assert (first.rating, second.rating, second.name) == ("share", None, "One, again")
    assert second.seed != first.seed


def test_what_went_wrong_is_said_and_the_next_goes_on(shelf, tmp_path):
    shelf.model.fail = True
    shelf.order(tmp_path, song(), [ask(WHOLE)])
    until(lambda: shelf.get(tmp_path, "A").status == "failed")
    assert shelf.get(tmp_path, "A").error == "No memory left."


def test_one_that_was_being_made_goes_on_where_it_was(shelf, tmp_path):
    heard_now[0] = heard(compose(ask(WHOLE), song(), {}, "A"))
    option = compose(ask(WHOLE), song(), {}, "A").model_copy(
        update={"status": "making", "session": "s9", "tries": 1}
    )
    shelf.put(tmp_path, option)
    shelf.start()
    until(lambda: shelf.get(tmp_path, "A").status == "ready")
    assert shelf.model.begun == []
    assert (tmp_path / "full/A.mp3").read_bytes() == b"ID3s9"
