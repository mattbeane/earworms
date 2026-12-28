# Earworms

Loop a vocal idea, sing over it and edit the notes on a staff. A song is 1 to 128 bars in any common meter and key, with up to twelve voices, and you can keep as many songs as you like. The browser plays and records. A local Python process transcribes, engraves and saves the score.

## Start

Install [uv](https://docs.astral.sh/uv/) and [FFmpeg](https://ffmpeg.org/). On macOS double-click **Earworms.command**, or run the following in the repository.

```sh
uv sync --frozen
uv run python server.py
```

Open [the score in Chrome](http://127.0.0.1:4177). Leave the server running. The app binds to loopback. Use wired headphones to reduce bleed and recording delay. A new checkout opens an empty score. Set the tempo before adding audio. It locks while any recorded part is in the score.

**Songs** are in the menu at the top. **All songs** lists them, with the recordings waiting in the inbox. There you can also sing a new one without a tempo, add recordings, type a line, or shelve a song. Recordings dropped anywhere on the page become songs. **New song** starts an empty one. Set its length in bars beside the tempo. You can lengthen a song at any time, and it will not cut bars that hold music.

**If a draft's rhythm looks wrong,** tap along to Voices with **Tap the tempo**, then draft it again at that tempo.

**Record** plays the song once so you can listen, then records each repeat as a separate take, as long as the song. Choose **Use my own** to estimate pitch, rhythm and words, or match a part to reuse its rhythm and lyrics. Click **Finish take** to stop early. Cancel discards that recording session. Under **Takes**, listen alone or against the loop and add the pass you like. The latest 80 saved takes appear here. Imports use the length of the song after leading silence.

**Write** accepts typed or dictated pitches with octave numbers, such as `C3 E3 G3`. Choose a part to copy its timing, or choose Free rhythm for eighth notes. In Free rhythm, `C3/4 E3/8` sets individual lengths. You can also request a fixed interval, such as *an octave above the first part*. The parser recognizes unison, semitone, minor or major third, fourth, fifth and octave. Inspect dictated text before applying. It does not interpret arbitrary prose.

**Edit as in MuseScore or Sibelius.** Click a note, a rest or a measure to pick it. Shift-click or drag for more, over measures and voices. Right-click for what you can do with it. The menus over the staff hold every command, and **?** finds one by name with its key. [FEATURES.md](FEATURES.md) lists them beside what notation programs do.

- **Copy measures**: pick them, ⌘C, click the measure to write over, ⌘V. **R** repeats what is picked right after itself, and ⌘D duplicates measures and makes room.
- **Clear** what is picked with Backspace. ⌘⌫ deletes the measures themselves and closes the gap in every voice.
- **Write notes** with the pencil (**N**) and the mouse, or by letter. 1 to 7 are lengths from a 64th to a whole note.
- **Drag** a note up or down for pitch and sideways for time, or the handle over it for its length.

A longer note covers what follows it, and a shorter one leaves a rest. After a changed rest the next note comes in sooner or later and ends where it did. **Push** moves everything after it along instead, which takes a sung line off its recording. Measures copied, cleared or deleted take their recordings with them.

**Move a whole melody** by its first note: the rest of that voice follows with its recording, so voice and notation stay together. The song grows if it has to. Hold Option while you drag to move the first note alone.

Use the clef menu under each voice to switch between automatic, treble, bass, alto and tenor. Changing clefs preserves pitches and carries over to MusicXML. **Bars** beside Loop plays only those bars.

Edit the title and voice names in place. Space toggles playback. Use M to mute and S to solo. Undo and redo apply to this browser session.

A press sounds at once: recordings are decoded while the page opens, and each note is struck just before it is due. A press beside a note is meant for it, within about a dozen pixels; the one it would pick lights up under the pointer.

**Voices** plays original takes and uses keys for written parts. **Keys** plays the current notation, including edits. **Both** lets you compare. Audio takes retain the original pitch and timing. Export MusicXML or MIDI for further editing.

## Full songs (in progress)

`yolo.py` writes a song as a two-voice ABC score, one sung line and one instrument's answers, and has a model make a full song from it: ACE Music's API (15 cents a song, the key in `~/.config/earworms/ace-key`) or ACE Music Flash on this computer (`acemusic`). There is no button for it yet. `/bakeoff.html` plays songs from `.local/yolo` without saying which model made them. The API gets the score, words and style, never a recording.

## How it listens

A sung line slides and scoops, so pitch alone doesn't say where its notes are. `listen.py` goes by syllables. A speech model writes the words, an aligner finds when each letter is sung, and each syllable gets the pitch it settles on, or several where it holds several. Words the aligner can't find in the sound are dropped, since speech models make up lyrics for scat. Where there are no words, dips in loudness and settled pitches mark the notes. `vocals.py` then finds the tempo and rhythm together. A line whose words come round again is taken to do so after whole bars.

Pitch detection works without either model, less well. Both go in the data folder:

```sh
mkdir -p .local
curl -fL https://huggingface.co/ggerganov/whisper.cpp/resolve/main/ggml-large-v3-turbo-q5_0.bin -o .local/whisper-turbo.bin
curl -fL https://dl.fbaipublicfiles.com/mms/torchaudio/ctc_alignment_mling_uroman/model.pt -o .local/aligner.pt
```

A smaller whisper.cpp model works as `whisper.bin`. Restart after adding one. Everything runs on this computer.

Expect to correct fast flutters inside one syllable, which are quicker than the sixteenth-note grid, and half-whispered syllables, which borrow the pitch beside them. Scat has no words to go by and comes out rougher. Use a quiet room.

## Songs from recordings

`POST /api/import?name=Fridge.m4a` with a recording as its body drafts a whole new song: the melody in tune with the singer, a tempo guessed from the rhythm and the lines that repeat, a syllable on each note, and as many bars as it needs. The grid follows a singer who drifts. The guess is most often wrong by half or double. `POST /api/songs/{song}/redraft` with `{"revision", "bpm", "pickup"}` drafts it again at the tempo you give. The same recording always makes the same song, and the original file is kept.

`GET /api/waiting` lists recordings in `~/Music/Earworms Inbox` (or `EARWORMS_INBOX`), and in Voice Memos when macOS allows it. Voice Memos' folder needs Full Disk Access for the app that runs the server. `POST /api/waiting/{id}/import` takes one in without moving or changing the file. The Pi Roam plugin shows this same page inside Pi. Only pages from this computer may frame it.

## Your files

The browser sends audio only to the server on this computer. The server keeps score.json, prior score revisions, takes and the optional model under `.local/`, which Git ignores. The first song is at the top of that folder. Every other has a folder of its own in `songs/`. Removing a voice from the score leaves its take on disk. Back up the folder separately. Set `EARWORMS_DATA` to a different directory before starting the server to use another library. Set `EARWORMS_PORT` for another loopback port.

To edit from Codex, read `GET /api/score`, modify the returned score object and send a JSON body containing `revision` and `score` to `PUT /api/score` with header `X-Earworms: local`. Add `?song=<id>` for a song other than the first (`GET /api/songs` lists them). Times are sixteenths from the start of the song, with fractions (multiples of 1/1260) in tuplets and below a 16th, and pitches are MIDI numbers. `notation.py` says what else a score holds. What says nothing is left out. A 409 means the score changed. Re-read it and preserve the other edits. The app looks for external revisions every second and adds them to what Undo takes back. The UI and API never rewrite an existing audio file.

## Verify

```sh
uv sync --frozen
uv run python -m pytest -q
uv run ruff check .
npm test
uv run playwright install chromium
uv run python tests/browser.py
```

`uv run python tests/browser.py webkit` runs the notation tests in the browser engine of Pi's Mac app (`uv run playwright install webkit` first). `tests/fuzz.mjs` chains random edits, and pytest checks that the engine takes and engraves every score they leave.

The browser test uses a disposable data directory, a simulated microphone and a 220 Hz reference tone. It checks recording, cancellation, track release, take review, adding a third voice, timing and pitch drags, click entry, clef changes, undo, reload, and a four-bar song with a drag across a barline.
