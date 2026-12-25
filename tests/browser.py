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
        box = page.locator(".notehead").first.bounding_box()
        x = box["x"] + box["width"] / 2
        y = box["y"] + box["height"] / 2
        page.mouse.move(x, y)
        page.mouse.down()
        page.mouse.move(x, y - 18, steps=3)
        page.mouse.up()
        expect(page.locator("#pitch")).to_have_text("B3")
        expect(page.locator("#saved")).to_have_text("Saved locally")
        page.click("#undo")
        page.wait_for_selector("#redo:enabled")
        page.reload()
        page.wait_for_selector('[data-part="2"]')
        assert page.locator("#pitch").text_content() == "A3"
        assert len(json.loads((path / "score.json").read_text())["parts"]) == 3
        page.set_viewport_size({"width": 390, "height": 780})
        assert page.evaluate("document.documentElement.scrollWidth") <= 390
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
            env=dict(os.environ, EARWORMS_DATA=folder, EARWORMS_PORT=port),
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
