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
    page.select_option("#entry", "2")
    # A press on a rest picks it; a letter writes a note there.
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
    # Click the bottom line of the blank bass staff directly under beat two.
    x, _ = center(page.locator('[data-part="1"][data-start="4"] .notehead'))
    _, y = center(last.locator(":scope > path").nth(4))
    page.mouse.click(x, y)
    expect(page.locator('[data-part="3"][data-start="4"] .notehead')).to_be_visible()
    assert parts()[3]["notes"] == [{"pitch": 43, "start": 4, "length": 2, "word": ""}]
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


def test_longer(page, path, url):
    """A new song, four bars long: notes in a later bar, a drag into another, a take of the whole length, the first untouched."""
    page.set_viewport_size({"width": 1280, "height": 900})
    first = (path / "score.json").read_bytes()
    page.click("#newSong")
    page.wait_for_url("**/?song=*")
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
    x, y = center(there)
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
    expect(page.locator("#msg")).to_contain_text("music up to bar 4")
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
    assert page.locator("#songList li").count() == 3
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
