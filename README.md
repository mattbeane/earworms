# Earworms

Loop a vocal idea, sing over it and edit the notes on a staff. This version works with one bar of 4/4, up to twelve monophonic parts and a sixteenth-note grid. The browser plays and records. A local Python process transcribes, engraves and saves the score.

## Start

Install [uv](https://docs.astral.sh/uv/) and [FFmpeg](https://ffmpeg.org/). On macOS double-click **Earworms.command**, or run the following in the repository.

```sh
uv sync --frozen
uv run python server.py
```

Open [the score in Chrome](http://127.0.0.1:4177). Leave the server running. The app binds to loopback. Use wired headphones to reduce bleed and recording delay. A new checkout opens an empty score. Set the tempo before adding audio. It locks while any recorded part is in the score.

**Record** gives you a bar to listen, then records each repeat as a separate take. Choose **Use my own** to estimate pitch, rhythm and words, or match a part to reuse its rhythm and lyrics. Click **Finish take** to stop early. Cancel discards that recording session. Under **Takes**, listen alone or against the loop and add the pass you like. The latest 80 saved takes appear here. Imports use the first bar after leading silence.

**Write** accepts typed or dictated pitches with octave numbers, such as `C3 E3 G3`. Choose a part to copy its timing, or choose Free rhythm for eighth notes. In Free rhythm, `C3/4 E3/8` sets individual lengths. You can also request a fixed interval, such as *an octave above the first part*. The parser recognizes unison, semitone, minor or major third, fourth, fifth and octave. Inspect dictated text before applying. It does not interpret arbitrary prose.

**Edit timing** by dragging left or right. Use ← and → to shift one sixteenth at a time. The preview shows the beat, pitch and resulting length. If the next note or the end of the bar gets in the way, only the note you move gets shorter. You cannot drop a note on an occupied beat. Press Escape to cancel a drag.

**Add notes** by clicking a rest or an open spot on the staff. Choose the duration under **Click to add**. The vertical position sets the pitch. To start from scratch choose **Write → Add a blank staff**.

**Edit pitch** by dragging vertically or pressing ↑ and ↓ for semitones. Hold Shift with those keys to move an octave. Select a note to change its word, start or length. Use the clef menu under each voice to switch between automatic, treble, bass, alto and tenor. Changing clefs preserves pitches and carries over to MusicXML.

Edit the title and voice names in place. Space toggles playback. Use M to mute and S to solo. Undo and redo apply to this browser session.

**Voices** plays original takes and uses keys for written parts. **Keys** plays the current notation, including edits. **Both** lets you compare. Audio takes retain the original pitch and timing. Export MusicXML or MIDI for further editing.

## Local speech recognition

Pitch detection works without a speech model. For English dictation and draft lyric recognition, place a whisper.cpp model in the data folder as `whisper.bin`. For example, download [base.en Q5](https://huggingface.co/ggerganov/whisper.cpp/blob/main/ggml-base.en-q5_1.bin) from its publisher.

```sh
mkdir -p .local
curl -fL https://huggingface.co/ggerganov/whisper.cpp/resolve/main/ggml-base.en-q5_1.bin -o .local/whisper.bin
```

Restart after replacing the model. Pitch slides, repeated syllables, consonants and room echo can fool the estimators. Free rhythm assigns one recognized word per detected note in order. Correct lyrics and timing after capture. Use a quiet room and sing one line at a time.

## Your files

The browser sends audio only to the server on this computer. The server keeps score.json, prior score revisions, takes and the optional model under `.local/`, which Git ignores. Removing a voice from the score leaves its take on disk. Back up the folder separately. Set `EARWORMS_DATA` to a different directory before starting the server to work on another song. Set `EARWORMS_PORT` for another loopback port.

To edit from Codex, read `GET /api/score`, modify the returned score object and send a JSON body containing `revision` and `score` to `PUT /api/score` with header `X-Earworms: local`. Times are integer sixteenths, pitches are MIDI numbers. A 409 means the score changed. Re-read it and preserve the other edits. The app checks for external revisions on window focus. The UI and API never rewrite an existing audio file.

## Verify

```sh
uv sync --frozen
uv run python -m pytest -q
uv run ruff check .
npm test
uv run playwright install chromium
uv run python tests/browser.py
```

The browser test uses a disposable data directory, a simulated microphone and a 220 Hz reference tone. It checks recording, cancellation, track release, take review, adding a third voice, timing and pitch drags, click entry, clef changes, undo and reload.
