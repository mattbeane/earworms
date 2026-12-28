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

**Listen again** drafts a recording anew, for songs from before the listener learned something. Undo brings the old notes back.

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

## Full songs

A song can grow into whole ones, sung and played, on this computer and for free. **Full songs**, under the staff, lists them as options A, B, C. Each is a strip of parts (A1, A2…): press one to hear the song from there. Yellow parts sing the song's own bars. The rest was written around them.

Pi writes them. Open the song in Pi with the [Earworms plugin](https://github.com/mattbeane/earworms-roam) and press **Yolo**, with a word about the style if you have one. Three options come back. Say which parts you like ("the hook of A2, the bridge of C6, in B's style") and Pi scores them together as the next option, in one key and tempo. **Put on the staff** makes an option's notes, words and chords a version of the song, to edit.

[ACE Music Flash](https://github.com/ACE-Music/ACE-Music-V1-Flash) plays them. It is a program of its own, with its own license, and needs an Apple silicon Mac or a good graphics card, and about 13 GB of disk:

```sh
curl -fsSL https://github.com/ACE-Music/ACE-Music-V1-Flash/releases/latest/download/install.sh | sh
~/.local/bin/acemusic setup
~/.local/bin/acemusic download
```

- **It takes its time.** On an M1 Max a three-minute song takes 7 to 10 minutes, and options are made one after another. You can close the page meanwhile. Earworms starts Flash when it needs it and stops it five minutes after the last one.
- **It follows the score, not the last performance.** A part taken from another option keeps its notes, words and chords; the band plays it anew. A riff the model made up is in no score: sing it in, or describe it.
- **It holds one sung line and one answering instrument,** in one meter, in sixteenths. Stacked harmonies and triplets don't go in.
- **It is checked.** Earworms listens for the song's own notes in the result. If they are no more there than by chance, it is played once more, and says so if the tune is still lost.

## How it listens

A sung line slides and scoops, so pitch alone doesn't say where its notes are. `listen.py` goes by syllables. A speech model writes the words, an aligner finds when each letter is sung, and each syllable gets the pitch it settles on, or several where it holds several. Words the aligner can't find in the sound are dropped, since speech models make up lyrics for scat. Where there are no words, a syllable is still an attack: the listener finds where new sound comes in, and each stretch between two attacks gets the pitch it settles on. `vocals.py` then finds the tempo and rhythm together. People sing in even eighths, and the time between their attacks gives the tempo of scat, where each phrase comes in on the beat again after a breath. A line whose words come round again is taken to do so after whole bars.

Pitch detection works without either model, less well. Both go in the data folder:

```sh
mkdir -p .local
curl -fL https://huggingface.co/ggerganov/whisper.cpp/resolve/main/ggml-large-v3-turbo-q5_0.bin -o .local/whisper-turbo.bin
curl -fL https://dl.fbaipublicfiles.com/mms/torchaudio/ctc_alignment_mling_uroman/model.pt -o .local/aligner.pt
```

A smaller whisper.cpp model works as `whisper.bin`. Restart after adding one. Everything runs on this computer.

Expect to correct fast flutters inside one syllable, which are quicker than the sixteenth-note grid, and half-whispered syllables, which borrow the pitch beside them. Scat has no words to go by: expect about one note in ten to be off by more than a semitone, mostly in slides. Use a quiet room.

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

## License

Earworms is free software under the [GNU General Public License](LICENSE), version 3 or later. Two libraries it listens with, Parselmouth and cmudict, are under the same one. ACE Music Flash is a separate program with its own license.
