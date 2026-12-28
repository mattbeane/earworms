"""Real browser, synthetic mic, temporary storage. Run with uv run python tests/browser.py."""

import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

import numpy as np
from playwright.sync_api import expect, sync_playwright
from scipy.io import wavfile


def center(node):
    box = node.bounding_box()
    return box["x"] + box["width"] / 2, box["y"] + box["height"] / 2


def drag_note(page, node, dx, dy):
    x, y = center(node)
    page.mouse.move(x, y)
    page.mouse.down()
    page.mouse.move(x + dx, y + dy, steps=5)
    expect(page.locator("#marker")).to_be_visible()
    page.mouse.up()
    expect(page.locator("#saved")).to_have_text("Saved locally")


def test_editor(page, path):
    def parts():
        return json.loads((path / "score.json").read_text())["parts"]

    before = parts()
    head = page.locator('[data-part="1"][data-index="0"] .notehead').first
    rest = page.locator('[data-part="1"][data-start="4"].rest use').first
    dx = (center(rest)[0] - center(head)[0]) / 4
    drag_note(page, head, dx, 2)
    expect(page.locator("#start")).to_have_value("1")
    assert parts()[1]["notes"][0] == dict(before[1]["notes"][0], start=1)
    # A start off the beat splits a quarter across a tie. Moving back reunites it.
    expect(page.locator('[data-part="1"][data-index="0"]')).to_have_count(2)
    lead = page.locator('[data-part="1"][data-start="0"].rest use').first
    drag_note(page, head, center(lead)[0] - center(head)[0], -1)
    expect(page.locator("#start")).to_have_value("0")
    assert parts() == before
    for key, start in [("Alt+ArrowRight", "1"), ("Alt+ArrowLeft", "0")]:
        page.keyboard.press(key)
        expect(page.locator("#start")).to_have_value(start)
    # A press on a rest picks it; a letter writes a note there, as long as the length chosen last.
    page.click("[data-length-key='2']")
    page.click("#undo")
    rest.click()
    expect(page.locator("#selection")).to_contain_text("Rest")
    page.keyboard.press("a")
    page.wait_for_selector('[data-part="1"][data-start="4"].note')
    expect(page.locator("#saved")).to_have_text("Saved locally")
    page.locator('[data-part="1"][data-start="4"].note use').first.click()
    expect(page.locator("#start")).to_have_value("4")
    expect(page.locator("#length")).to_have_value("2")
    added = parts()
    assert len(added[1]["notes"]) == 2
    for _ in range(3):
        page.keyboard.press("Alt+ArrowLeft")
    page.keyboard.press("Alt+ArrowLeft")
    expect(page.locator("#msg")).to_contain_text("taken")
    page.click("#undo")
    page.wait_for_timeout(200)
    while parts() != added:
        page.click("#undo")
        page.wait_for_timeout(200)
    test_lengths(page, parts)
    assert parts() == added
    page.locator(".clef-select").nth(1).select_option("tenor")
    expect(page.locator(".staff").nth(1)).to_have_attribute("data-clef", "tenor")
    assert parts()[1] == dict(added[1], clef="tenor")
    page.click("[data-tab=write]")
    page.click("#blank")
    last = page.locator(".staff").nth(3)
    expect(last).to_be_visible()
    # With the pencil, press the bottom line of the blank bass staff directly under beat two.
    page.click("#pencil")
    page.keyboard.press("4")
    x, _ = center(page.locator('[data-part="1"][data-start="4"] .notehead'))
    _, y = center(last.locator(":scope > path").nth(4))
    page.mouse.click(x, y)
    expect(page.locator('[data-part="3"][data-start="4"] .notehead')).to_be_visible()
    expect(page.locator("#saved")).to_have_text("Saved locally")
    assert parts()[3]["notes"] == [{"pitch": 43, "start": 4, "length": 2, "word": ""}]
    page.click("#pencil")
    page.click("#undo")
    expect(last.locator(".notehead")).to_have_count(0)
    page.reload()
    expect(page.locator(".clef-select").nth(1)).to_have_value("tenor")
    assert parts()[1]["notes"] == added[1]["notes"]


def test_lengths(page, parts):
    """Lengths of notes and rests: the keys, faster than the engraving, the palette and the handle."""

    def line():
        return [(n["start"], n["length"]) for n in parts()[1]["notes"]]

    def becomes(want):
        for _ in range(60):
            if line() == want and page.locator("#saved").text_content() == "Saved locally":
                return
            page.wait_for_timeout(50)
        assert line() == want

    was = line()
    assert was[1] == (4, 2)
    page.locator('[data-part="1"][data-start="4"].note use').first.click()
    for key, length in [("5", 4), (".", 6), ("[", 5), ("4", 2)]:
        page.keyboard.press(key)
        becomes([was[0], (4, length)])
    for _ in range(5):
        page.keyboard.press("]")
    becomes([was[0], (4, 7)])
    page.click('[data-length-key="1"]')
    becomes([was[0], (4, 1)])
    # The keys stayed with the staff.
    page.keyboard.press("ArrowUp")
    page.keyboard.press("ArrowDown")
    beat = page.locator('[data-part="1"][data-start="8"].rest use').first
    box, there = page.locator("#handle").bounding_box(), center(beat)
    page.mouse.move(box["x"] + 11, box["y"] + 11)
    page.mouse.down()
    page.mouse.move(*there, steps=6)
    expect(page.locator("#bubble")).to_have_text("Quarter")
    page.mouse.up()
    becomes([was[0], (4, 4)])
    page.keyboard.press("4")
    becomes(was)


def test_notation(page, path, url):
    """What notation programs do with measures, and the signs: on a song of its own, by mouse, menu and key."""
    page.set_viewport_size({"width": 1300, "height": 950})
    page.goto(url + "/?song=main")
    page.wait_for_selector("#staff .note")
    page.click("#newSong")
    page.wait_for_url(lambda now: not now.endswith("main"))
    home = path / "songs" / page.url.split("song=")[1]
    expect(page.locator("#saved")).to_have_text("Saved locally")

    def saved():
        for _ in range(100):
            if page.locator("#saved").text_content() == "Saved locally":
                break
            page.wait_for_timeout(30)
        return json.loads((home / "score.json").read_text())

    def line(voice=0):
        return " ".join(
            f"{n['start']:g}+{n['length']:g}:{n['pitch']}" for n in saved()["parts"][voice]["notes"]
        )

    def open_staff(bar, at=0.93, voice=0):
        staff = page.locator(f'#staff .staff[data-part="{voice}"][data-bar="{bar}"]')
        lines = [box.bounding_box() for box in staff.locator(":scope > path").all()[:5]]
        first, last = lines[0], lines[-1]
        return first["x"] + first["width"] * at, (last["y"] + first["y"]) / 2 + (
            last["y"] - first["y"]
        ) * 0.62

    def menu(name, item):
        page.click(f'#menus summary:text-is("{name}")')
        page.click(f'#menus .item:has(span:text-is("{item}"))')

    def answer(**values):
        for name, value in values.items():
            field = page.locator(f'#ask [name="{name}"]')
            (field.select_option if field.evaluate("e => e.tagName") == "SELECT" else field.fill)(value)
        page.click("#ask .primary")

    def key(*pressed):
        for each in pressed:
            page.keyboard.press(each)

    page.fill("#bars", "4")
    page.locator("#bars").blur()
    menu("Voices", "Add a voice")
    menu("Voices", "Add a voice")
    page.wait_for_selector('.staff[data-part="1"][data-bar="3"]')
    # Letters write along from the measure picked, in the length chosen.
    page.mouse.click(*open_staff(0))
    expect(page.locator("#selection")).to_contain_text("Measure 1")
    key("n", "5", "c", "d", "e", "f", "n")
    assert line() == "0+4:60 4+4:62 8+4:64 12+4:65"

    # One measure, copied with the keys and pasted into the third.
    page.mouse.click(*open_staff(0))
    key("Meta+c")
    page.mouse.click(*open_staff(2))
    key("Meta+v")
    assert line() == "0+4:60 4+4:62 8+4:64 12+4:65 32+4:60 36+4:62 40+4:64 44+4:65"
    # A pair of them, Shift-clicked, pasted by right-click past the end: the song grows.
    page.mouse.click(*open_staff(0))
    page.keyboard.down("Shift")
    page.mouse.click(*open_staff(1))
    page.keyboard.up("Shift")
    expect(page.locator("#selection")).to_contain_text("Measures 1 to 2")
    key("Meta+c")
    page.mouse.click(*open_staff(3), button="right")
    page.click('#point .item:has-text("Paste")')
    assert saved()["bars"] == 5
    assert line().endswith("48+4:60 52+4:62 56+4:64 60+4:65")
    # A stretch dragged over open staff, from beat 2 of the first measure to beat 3, and repeated.
    _, y = open_staff(0, 0.5)
    a, b = (
        center(page.locator('[data-part="0"][data-start="4"].note .notehead').first)[0],
        center(page.locator('[data-part="0"][data-start="8"].note .notehead').first)[0],
    )
    page.mouse.move(a - (b - a) / 2, y)
    page.mouse.down()
    page.mouse.move((a + b) / 2, y, steps=3)
    page.mouse.move(b, y, steps=3)
    page.mouse.up()
    expect(page.locator("#selection")).to_contain_text("2 notes")
    # Cleared by Backspace, the measure stays; deleted by ⌘⌫, what follows closes up.
    page.mouse.click(*open_staff(0))
    key("Backspace")
    assert line().startswith("32+4:60") and saved()["bars"] == 5
    key("Meta+Backspace")
    assert line().startswith("16+4:60") and saved()["bars"] == 4
    key("Meta+z", "Meta+z")
    assert line().startswith("0+4:60") and saved()["bars"] == 5
    menu("Measures", "Duplicate the measure")
    assert line().startswith("0+4:60 4+4:62 8+4:64 12+4:65 16+4:60") and saved()["bars"] == 6
    menu("Measures", "Insert a measure before")
    assert saved()["bars"] == 7
    key("Meta+z", "Meta+z")
    menu("Measures", "Delete the empty measures at the end")
    assert saved()["bars"] == 4

    # Rhythm and pitch: a triplet, a tie, a chord, flats and a key.
    page.locator('[data-part="0"][data-start="0"].note use').first.click()
    key("Shift+Digit3")
    page.wait_for_selector(".tuplet")
    key("4", "g")
    # The length chosen is on paper: an eighth of the triplet.
    notes = saved()["parts"][0]["notes"]
    assert saved()["parts"][0]["tuplets"] == [{"start": 0, "length": 4, "n": 3, "m": 2}]
    assert [round(n["start"], 3) for n in notes[:3]] == [0, 1.333, 4]
    page.locator('[data-part="0"][data-start="8"].note use').first.click()
    key("Alt+Digit3", "Shift+b")
    assert saved()["parts"][0]["notes"][3].get("chord") == [59, 67]
    page.locator('[data-part="0"][data-start="12"].note use').first.click()
    key("-")
    assert saved()["parts"][0]["notes"][4]["pitch"] == 64
    page.click("#key")
    answer(key="-3 0")
    expect(page.locator("#key")).to_have_text("E♭")
    menu("Measures", "Time signature…")
    answer(meter="6/8")
    expect(page.locator("#meter")).to_have_text("6/8")
    assert saved()["meters"] == [{"bar": 0, "beats": 6, "unit": 8}] and saved()["bars"] == 6
    key("Meta+z")
    # Marks, dynamics and lines, on and off.
    page.locator('[data-part="0"][data-start="32"].note use').first.click()
    page.keyboard.down("Shift")
    page.locator('[data-part="0"][data-start="44"].note use').first.click()
    page.keyboard.up("Shift")
    key("Shift+s", "s", "Shift+Comma")
    menu("Marks", "Dynamic: mp")
    part = saved()["parts"][0]
    assert [n.get("marks") for n in part["notes"] if 32 <= n["start"] < 48] == [["staccato"]] * 4
    assert {s["kind"] for s in part["spans"]} == {"slur", "crescendo"}
    page.wait_for_selector(".dynam")
    key("Shift+s")
    assert not any(n.get("marks") for n in saved()["parts"][0]["notes"])
    # Chord symbols go from beat to beat with Space.
    page.mouse.click(*open_staff(0))
    key("Shift+k")
    for symbol in ["Ebmaj7", "", "Cm7/G"]:
        page.keyboard.type(symbol)
        key("Space")
    key("Escape")
    assert saved()["chords"] == [{"at": 0, "text": "Ebmaj7"}, {"at": 8, "text": "Cm7/G"}]
    # Repeats, heard: the first measure twice, then on.
    page.mouse.click(*open_staff(0))
    menu("Repeats", "Repeat signs around what is picked")
    assert saved()["signs"] == [{"bar": 0, "start": True, "end": 2}]
    length = page.evaluate(
        """async () => { const [E, P] = await Promise.all([import('/edit.js'), import('/play.js')]);
        const { score } = await (await fetch('/api/score' + location.search)).json();
        return P.seconds(P.heard(score, { order: E.order(score) })) / P.seconds(P.heard(score)); }"""
    )
    assert abs(length - 5 / 4) < 0.001
    # Everything has a name to find it by, and the keyboard on the screen plays notes in.
    key("Escape", "?")
    page.keyboard.type("piano")
    key("Enter")
    expect(page.locator("#keyboard")).to_be_visible()
    page.mouse.click(*open_staff(1))
    key("5")
    page.locator('#keyboard button[aria-label="C4"]').click()
    page.locator('#keyboard button[aria-label="E4"]').click()
    assert "16+4:60 20+4:64" in line()
    menu("Voices", "Mixer and sounds…")
    page.select_option("#ask select >> nth=0", "choir")
    page.click("#ask .primary")
    assert saved()["parts"][0]["sound"] == "choir"
    with page.expect_download() as got:
        menu("File", "WAV, as it sounds now")
    _, sides = wavfile.read(got.value.path())
    assert sides.shape[1] == 2 and abs(sides).max() > 3000
    with page.expect_download() as got:
        menu("File", "PNG picture")
    assert Path(got.value.path()).read_bytes()[:4] == b"\x89PNG"
    with page.expect_download() as got:
        menu("File", "MusicXML, for other notation programs")
    # A score dropped into the list of songs is a song.
    page.click("#openSongs")
    page.set_input_files(
        "#addFiles",
        {
            "name": "Back.musicxml",
            "mimeType": "text/xml",
            "buffer": Path(got.value.path()).read_bytes(),
        },
    )
    page.wait_for_url(lambda now: now.split("song=")[1] != home.name)
    page.wait_for_selector(".harm")
    page.screenshot(path=os.environ.get("EARWORMS_SHOT", str(path / "long.png")) + ".notation.png")


def test_ties(page, path, url):
    """The arc of a tie is picked by a press and taken out by Delete; once more leaves the note shorter."""
    ask = {"X-Earworms": "local", "Content-Type": "application/json"}
    with urllib.request.urlopen(
        urllib.request.Request(url + "/api/songs", b'{"title":"Ties"}', ask)
    ) as answer:
        made = json.load(answer)["song"]
    home = path / "songs" / made / "score.json"
    notes = [
        {"start": 0, "length": 4, "pitch": 60, "word": ""},
        {"start": 6, "length": 4, "pitch": 62, "word": "oh"},
        {"start": 12, "length": 8, "pitch": 64, "word": ""},
    ]
    parts = [{"name": "Me", "notes": notes, "clips": []}]
    home.write_text(json.dumps({"title": "Ties", "bpm": 90, "bars": 2, "sections": [], "parts": parts}))
    page.goto(f"{url}/?song={made}")
    page.wait_for_selector("#staff .tie")
    assert page.locator("#staff .tie").count() == 2

    def held():
        page.wait_for_timeout(500)
        return [(n["start"], n["length"]) for n in json.loads(home.read_text())["parts"][0]["notes"]]

    x, y = center(page.locator("#staff .tie").first)
    page.mouse.move(x, y)
    expect(page.locator("#staff .tie.near")).to_have_count(1)
    page.mouse.click(x, y)
    expect(page.locator("#staff .tie.sel")).to_have_count(1)
    expect(page.locator("#selection")).to_contain_text("Tie")
    page.keyboard.press("Backspace")
    assert held() == [(0, 4), (6, 2), (8, 2), (12, 8)]
    page.keyboard.press("Backspace")
    assert held() == [(0, 4), (6, 2), (12, 8)]
    # Over the barline, by the key, from the note itself.
    page.mouse.click(*center(page.locator('#staff .note[data-start="12"] .notehead')))
    page.keyboard.press("Alt+t")
    assert held() == [(0, 4), (6, 2), (12, 4), (16, 4)]
    expect(page.locator("#staff .tie")).to_have_count(0)
    page.keyboard.press("Meta+z")
    assert held()[-1] == (12, 8)


def test_full_songs(page, path, url):
    """Options play from the part that is pressed, one at a time, and keep what is said of them."""
    ask = {"X-Earworms": "local", "Content-Type": "application/json"}
    with urllib.request.urlopen(
        urllib.request.Request(url + "/api/songs", b'{"title":"Hook"}', ask)
    ) as answer:
        made = json.load(answer)["song"]
    home = path / "songs" / made
    (home / "full").mkdir()
    note = {"start": 0, "length": 8, "pitch": 60, "word": "Peas"}
    for ident, source in (("A", "song"), ("B", "")):
        pieces = [
            {
                "name": "Hook",
                "bars": 4,
                "key": "C",
                "sung": [note],
                "source": source,
                "own": source == "song",
            },
            {"name": "Bridge", "bars": 4, "key": "C", "sung": [note], "chords": [[0, "Am"]]},
        ]
        option = {
            "id": ident,
            "name": "Bossa",
            "style": "bossa nova",
            "key": "C",
            "bpm": 120,
            "pieces": pieces,
            "made": 1,
        }
        (home / "full" / f"{ident}.json").write_text(
            json.dumps({**option, "status": "ready", "took": 9})
        )
        tone = [
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=220:duration=16",
            "-b:a",
            "64k",
            home / "full" / f"{ident}.mp3",
        ]
        subprocess.run(["ffmpeg", "-v", "error", *tone], check=True)
    page.goto(f"{url}/?song={made}")
    expect(page.locator(".option h3")).to_have_text(["B Bossa", "A Bossa"])
    expect(page.locator("#yolo")).to_be_hidden()
    expect(page.locator("#yoloElsewhere")).to_be_visible()
    first, second = (page.locator(f'[data-option="{ident}"]') for ident in "AB")
    expect(first.locator(".mine")).to_have_text("A1Hook")
    first.locator(".form button").nth(1).click()
    expect(first.locator(".now")).to_have_text("A2Bridge")
    second.locator(".full-play").click()
    expect(second.locator(".now")).to_have_text("B1Hook")
    expect(first.locator(".full-play")).to_have_attribute("aria-pressed", "false")
    second.locator(".full-play").click()
    expect(second.locator(".full-play")).to_have_attribute("aria-pressed", "false")
    first.get_by_role("button", name="Fine").click()
    first.get_by_label("Note on A").fill("that bridge")
    first.get_by_label("Note on A").blur()
    expect(page.locator("#msg")).to_be_hidden()
    page.wait_for_timeout(300)
    page.reload()
    expect(first.locator('[aria-pressed="true"]')).to_have_text("Fine")
    expect(first.get_by_label("Note on A")).to_have_value("that bridge")
    second.get_by_role("button", name="Delete").click()
    second.get_by_role("button", name="Delete B for good?").click()
    expect(second).to_have_count(0)
    page.goto(f"{url}/?song={made}&in=app")
    page.evaluate("addEventListener('message', (e) => (window.asked = e.data))")
    page.fill("#steer", "bossa")
    page.click("#yolo button")
    page.wait_for_function("window.asked?.earworms === 'yolo'")
    assert page.evaluate("window.asked") == {"earworms": "yolo", "song": made, "steer": "bossa"}
    # Inside Pi's app another song is another page of the same: the staff of the option, a version of this song.
    first.get_by_role("button", name="Put on the staff").click()
    page.wait_for_url(lambda at: made not in at)
    expect(page.locator("#title")).to_have_text("Hook (A)")


HEARD = """(() => {
  const start = AudioBufferSourceNode.prototype.start;
  window.heard = [];
  AudioBufferSourceNode.prototype.start = function (when = 0, ...rest) {
    const { context } = this;
    heard.push({ at: performance.now() + Math.max(0, when - context.currentTime) * 1000, state: context.state });
    return start.call(this, when, ...rest);
  };
  for (const kind of ['pointerdown', 'keydown'])
    addEventListener(kind, () => (window.pressed = performance.now()), true);
})()"""


def test_sounds_at_once(page, path, url):
    """A press sounds within a few hundredths of a second, in a long song too, and beside a note as well as on it."""
    notes = [
        {"pitch": 45 + (i * 5) % 14, "start": i, "length": 1, "word": "la"}
        for i in range(16 * 40)
        if i % 16 not in (7, 9)
    ]
    song = {
        "title": "Long",
        "bpm": 90,
        "bars": 40,
        "parts": [{"name": v, "notes": notes} for v in ("One", "Two", "Three")],
    }
    ask = {"X-Earworms": "local", "Content-Type": "application/json"}
    with urllib.request.urlopen(urllib.request.Request(url + "/api/songs", b"{}", ask)) as answer:
        made = json.load(answer)["song"]
    with urllib.request.urlopen(f"{url}/api/revision?song={made}") as answer:
        revision = json.load(answer)
    body = json.dumps({"revision": revision, "score": song}).encode()
    urllib.request.urlopen(
        urllib.request.Request(f"{url}/api/score?song={made}", body, ask, method="PUT")
    ).close()
    page.add_init_script(HEARD)
    page.goto(f"{url}/?song={made}")
    page.wait_for_selector("#staff .note")
    page.wait_for_timeout(500)

    def lag(press, most):
        page.evaluate("heard.length = 0")
        press()
        for _ in range(60):
            if page.evaluate("heard.length"):
                break
            page.wait_for_timeout(25)
        first = page.evaluate("heard.length ? heard[0].at - pressed : null")
        assert first is not None and first < most, first
        page.wait_for_timeout(120)
        return round(first)

    lags = []
    # The very first press wakes the sound; those after it have it awake.
    for i, (dx, dy) in enumerate([(0, 0), (0, 0), (0, 9), (0, -9), (-7, 0), (6, 6)]):
        x, y = center(page.locator('.note[data-part="0"][data-start="8"] .notehead').first)
        lags.append(lag(lambda x=x + dx, y=y + dy: page.mouse.click(x, y), 60 if i else 350))
        expect(page.locator("#selection")).to_contain_text("1 · 3")
        page.keyboard.press("Escape")
    page.click('[data-mode="notes"]')
    lags.append(lag(lambda: page.click("#play"), 120))
    page.wait_for_selector("#staff .lit")
    page.click("#play")
    lags.append(lag(lambda: page.keyboard.press("Space"), 120))
    page.keyboard.press("Space")
    print("Milliseconds from a press to its sound:", lags)


def test_longer(page, path, url):
    """A new song, four bars long: notes in a later bar, a drag into another, a take of the whole length, the first untouched."""
    page.set_viewport_size({"width": 1280, "height": 900})
    first = (path / "score.json").read_bytes()
    page.click("#newSong")
    page.wait_for_url(lambda now: "song=" in now and not now.endswith("main"))
    expect(page.locator("#saved")).to_have_text("Saved locally")
    home = path / "songs" / page.url.split("song=")[1]

    def saved():
        return json.loads((home / "score.json").read_text())

    page.fill("#bpm", "180")
    page.locator("#bpm").blur()
    expect(page.locator("#saved")).to_have_text("Saved locally")
    page.fill("#bars", "4")
    page.locator("#bars").blur()
    expect(page.locator("#meta")).to_contain_text("4 bars")
    page.click("[data-tab=write]")
    page.fill("#line", "A3/1 B3/1 C4/4")
    page.click("#writeAdd")
    page.wait_for_selector('[data-start="32"] .notehead')
    page.screenshot(path=os.environ.get("EARWORMS_SHOT", str(path / "long.png")))
    note = page.locator('[data-start="32"].note use').first
    there = page.locator('[data-start="48"].rest use').first
    # Just after the bar line: a note goes where it is let go, not to the middle of the bar.
    bar = page.locator('#staff .staff[data-bar="3"] > path').first.bounding_box()
    x, y = bar["x"] + 6, center(there)[1]
    page.mouse.move(*center(note))
    page.mouse.down()
    page.mouse.move(x, y, steps=6)
    page.mouse.up()
    page.wait_for_selector(".note[data-start='48']")
    assert [n["start"] for n in saved()["parts"][0]["notes"]][:2] == [0, 16]
    assert saved()["parts"][0]["notes"][2]["start"] >= 48
    # The first note takes the others along; with Option it goes alone.
    head = page.locator('[data-index="0"].note use').first
    starts = [n["start"] for n in saved()["parts"][0]["notes"]]
    x, y = center(head)
    page.mouse.move(x, y)
    page.mouse.down()
    page.mouse.move(x + 30, y, steps=5)
    expect(page.locator("#bubble")).to_contain_text("whole melody")
    page.mouse.up()
    expect(page.locator("#start")).not_to_have_value("0")
    expect(page.locator("#saved")).to_have_text("Saved locally")
    by = saved()["parts"][0]["notes"][0]["start"]
    assert by > 0 and [n["start"] for n in saved()["parts"][0]["notes"]] == [s + by for s in starts]
    for _ in range(by):
        now = int(page.locator("#start").input_value())
        page.keyboard.press("Alt+ArrowLeft")
        expect(page.locator("#start")).to_have_value(str(now - 1))
    expect(page.locator("#saved")).to_have_text("Saved locally")
    assert [n["start"] for n in saved()["parts"][0]["notes"]] == starts
    page.keyboard.press("Alt+Shift+ArrowRight")
    expect(page.locator("#start")).to_have_value("1")
    expect(page.locator("#saved")).to_have_text("Saved locally")
    assert [n["start"] for n in saved()["parts"][0]["notes"]] == [1, *starts[1:]]
    page.keyboard.press("Alt+Shift+ArrowLeft")
    expect(page.locator("#start")).to_have_value("0")
    page.fill("#bars", "2")
    page.locator("#bars").blur()
    expect(page.locator("#msg")).to_contain_text("music after bar 2")
    page.click("[data-tab=rec]")
    page.select_option("#cycles", "1")
    page.click("#record")
    page.wait_for_selector("#keep", timeout=30000)
    page.click("#keep")
    page.wait_for_selector('.staff[data-part="1"]')
    clip = saved()["parts"][1]["clips"][0]
    assert (clip["at"], clip["bars"]) == (0, 4)
    rate, sound = wavfile.read(path / clip["audio"])
    assert abs(len(sound) / rate - 4 * 240 / 180) < 0.01
    page.click("#play")
    page.wait_for_selector(".lit[data-start='16']")
    page.click("#play")
    # Some bars alone: what plays stays in them.
    page.fill("#loopFrom", "2")
    page.fill("#loopTo", "2")
    page.locator("#loopTo").blur()
    page.click("#play")
    page.wait_for_selector("#staff .lit")
    for _ in range(12):
        lit = page.locator("#staff .lit").evaluate_all("(all) => all.map((e) => +e.dataset.start)")
        assert all(16 <= start < 32 for start in lit), lit
        page.wait_for_timeout(120)
    page.click("#play")
    # An edit made elsewhere shows by itself, and Undo takes it back.
    theirs = saved()
    mine = theirs["parts"][0]["notes"][0]["pitch"]
    theirs["parts"][0]["notes"][0]["pitch"] = mine + 3
    where = f"{url}/api/score{page.url[page.url.index('?') :]}"
    with urllib.request.urlopen(where.replace("score", "revision")) as answer:
        revision = json.load(answer)
    urllib.request.urlopen(
        urllib.request.Request(
            where,
            json.dumps({"revision": revision, "score": theirs}).encode(),
            {"X-Earworms": "local", "Content-Type": "application/json"},
            method="PUT",
        )
    ).close()
    page.locator('[data-index="0"][data-part="0"].note use').first.click()
    name = ["C", "C♯", "D", "D♯", "E", "F", "F♯", "G", "G♯", "A", "A♯", "B"][(mine + 3) % 12]
    expect(page.locator("#pitch")).to_contain_text(name)
    page.click("#undo")
    expect(page.locator("#saved")).to_have_text("Saved locally")
    page.wait_for_timeout(300)
    assert saved()["parts"][0]["notes"][0]["pitch"] == mine
    # Every song in a panel: a line typed there is one too, and a press opens it.
    page.click("#openSongs")
    page.fill("#scrapLine", "Peas are the couch of the garden")
    page.keyboard.press("Enter")
    expect(page.locator("#songList")).to_contain_text("Peas are the couch")
    assert page.locator("#songList li").count() == 9
    assert page.locator("text=Work on it with Pi").count() == 0
    page.screenshot(path=os.environ.get("EARWORMS_SHOT", str(path / "long.png")) + ".songs.png")
    page.click("#closeSongs")
    page.select_option("#song", "main")
    page.wait_for_url("**/?song=main")
    page.wait_for_selector('[data-part="2"]')
    assert (path / "score.json").read_bytes() == first


def exercise(path, url):
    # The browser simulator reads only a reference tone, never a hardware mic.
    clock = np.arange(48000 * 12) / 48000
    wavfile.write(path / "tone.wav", 48000, np.int16(9500 * np.sin(2 * np.pi * 220 * clock)))
    with sync_playwright() as pw:
        # Pi's app for the Mac shows pages with WebKit, which has no make-believe microphone to test recording with.
        if "webkit" in sys.argv:
            page = pw.webkit.launch().new_page()
            page.set_default_timeout(8000)
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.goto(url)
            page.click("[data-tab=write]")
            page.fill("#line", "A3/4")
            page.click("#writeAdd")
            page.wait_for_selector(".notehead")
            test_notation(page, path, url)
            test_sounds_at_once(page, path, url)
            test_full_songs(page, path, url)
            test_ties(page, path, url)
            assert not errors, errors
            return
        browser = pw.chromium.launch(
            args=[
                "--mute-audio",
                "--use-fake-ui-for-media-stream",
                "--use-fake-device-for-media-stream",
                "--use-file-for-fake-audio-capture=" + str(path / "tone.wav"),
            ]
        )
        page = browser.new_page()
        page.set_default_timeout(8000)
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.add_init_script("""const get=navigator.mediaDevices.getUserMedia.bind(navigator.mediaDevices);
            navigator.mediaDevices.getUserMedia=async p=>(window.stream=await get(p))""")
        page.goto(url)
        expect(page.locator("#saved")).to_have_text("Saved locally")
        page.click("[data-tab=write]")
        page.fill("#line", "A3/4")
        page.fill("#words", "test")
        page.click("#writeAdd")
        page.wait_for_selector(".notehead")
        page.wait_for_timeout(120)
        page.click("[data-tab=write]")
        page.fill("#line", "an octave below the first part")
        page.click("#writeAdd")
        page.wait_for_selector('[data-part="1"]')
        page.click("#play")
        page.wait_for_selector("#play[aria-label=Stop]")
        page.click("#play")
        page.select_option("#cycles", "2")
        page.select_option("#rhythm", "0")
        page.click("#record")
        page.wait_for_selector("#cancel")
        page.click("#cancel")
        page.wait_for_selector("#record")
        assert page.evaluate("window.stream.getTracks().every(t=>t.readyState==='ended')")
        page.click("#record")
        page.wait_for_selector("#keep", timeout=18000)
        assert page.locator("#library option").count() == 2
        assert page.evaluate("window.stream.getTracks().every(t=>t.readyState==='ended')")
        assert "A3" in page.locator("#detected").text_content()
        page.click("#withParts")
        page.wait_for_selector("#play[aria-label=Stop]")
        page.click("#keep")
        page.wait_for_selector('[data-part="2"]')
        assert page.locator(".track").count() == 3
        drag_note(page, page.locator(".notehead").first, 0, -18)
        expect(page.locator("#pitch")).to_have_text("B3")
        expect(page.locator("#saved")).to_have_text("Saved locally")
        page.click("#undo")
        page.wait_for_selector("#redo:enabled")
        page.reload()
        page.wait_for_selector('[data-part="2"]')
        assert page.locator("#pitch").text_content() == "A3"
        assert len(json.loads((path / "score.json").read_text())["parts"]) == 3
        test_editor(page, path)
        page.set_viewport_size({"width": 390, "height": 780})
        assert page.evaluate("document.documentElement.scrollWidth") <= 390
        test_notation(page, path, url)
        test_sounds_at_once(page, path, url)
        test_full_songs(page, path, url)
        test_ties(page, path, url)
        page.goto(url + "/?song=main")
        page.wait_for_selector("#staff .note")
        test_longer(page, path, url)
        assert not errors, errors
        browser.close()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as folder:
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = str(sock.getsockname()[1])
        address = "http://127.0.0.1:" + port
        server = subprocess.Popen(
            [sys.executable, "server.py"],
            env=dict(
                os.environ, EARWORMS_DATA=folder, EARWORMS_INBOX=folder + "/inbox", EARWORMS_PORT=port
            ),
        )
        try:
            for _ in range(100):
                if server.poll() is not None:
                    raise RuntimeError("Test server failed.")
                try:
                    with urllib.request.urlopen(address + "/api/revision", timeout=1):
                        break
                except OSError:
                    time.sleep(0.1)
            exercise(Path(folder), address)
            print("Browser smoke test passed.")
        finally:
            server.terminate()
            server.wait(timeout=10)
