# What notation programs do, and what Earworms does

The list is the common ground of MuseScore Studio 4's handbook, with its table of default keyboard shortcuts, and Flat's list of editor shortcuts (read December 26, 2026). Sibelius's, Dorico's, Finale's and Noteflight's own lists could not be read that day. Press **?** in Earworms for every command and its key. Tests cover each group: `tests/edit.test.mjs`, `tests/play.test.mjs`, `tests/test_score.py`, and `tests/browser.py` with a real mouse and keyboard in Chrome and WebKit.

| Standard | In Earworms |
| --- | --- |
| **Select** a note, a rest, a measure, a range over measures and staves, everything | Click; Shift-click; drag over open staff; double-click a measure for every voice; Shift with the arrows; ⇧⌘← → by measures; ⌘A |
| **Copy, cut, paste, swap** any range, over what is there | ⌘C ⌘X ⌘V ⇧⌘X, the right-click menu and the Edit menu. The song grows for it, and singing is copied along |
| **Repeat** a selection | R, or several times |
| **Clear** a range or a measure | Backspace. A whole measure loses its singing there too |
| **Measures**: insert before, after, many, at the end; delete; duplicate; trim | ⇧⌘I, ⌘B, ⌘⌫, ⌘D, and the Measures menu |
| **Lengths** from 64th to whole, dots, ties, halve and double | 1 to 7, `.`, T (⌥T, or a press on the arc and Delete takes a tie out), Q, W, `[` and `]` |
| **Tuplets**, 2 to 9 | Shift with the number; again for a plain note |
| **Enter notes** by mouse, letters, a piano on the screen, a MIDI keyboard | N, A to G, P, and Play → MIDI keyboard (Chrome) |
| **Chords** by letter and by interval | Shift with the letter; Option with 2 to 8, with Shift below |
| **Pitch** by semitone, step and octave; accidentals; other spelling; transpose | ↑ ↓, ⌥⇧↑ ↓, ⌘↑ ↓, `-` `=` `+`, J, Pitch → Transpose |
| **Key and time signatures** with changes, pickup measures | Click them on the staff, or the Measures menu |
| **Tempo** changes, swing | Measures menu. A song with a recording keeps one tempo |
| **Articulations, ornaments, fermata, breath, tremolo, rolled chords, slides, grace notes** | ⇧S ⇧N ⇧V ⇧O, `/`, the Marks menu. All are heard but tenuto, fermata and breath, which are only written |
| **Slurs, hairpins, 8va and 8vb, dynamics** | S, `<`, `>`, the Marks menu. Dynamics and hairpins are heard |
| **Lyrics** with hyphens and verses; **chord symbols**; text; rehearsal marks | ⌘L, ⌘K, ⇧T, ⇧M. Space goes on |
| **Repeats**, endings, D.C., D.S., Coda, Fine, double bars, line breaks | Repeats menu, followed in playback and MIDI |
| **Voices**: add, duplicate, reorder, remove; clefs; mixer with ten sounds, volume and pan | Voices menu |
| **Play** from the selection, loop it, metronome, practice speed, follow repeats | Space, L, M, the Play menu. Recordings keep their pitch when slower |
| **Find** a measure or section, any command; zoom | ⌘F, `?`, ⌘= ⌘- ⌘0 |
| **Undo and redo** | ⌘Z ⇧⌘Z |
| **Export** PDF, PNG, SVG, MusicXML, MIDI, WAV; one part alone | File menu |
| **Full songs** sung and played by a model on this computer, made of each other's parts | Full songs under the staff; Pi writes them |
| **Import** MusicXML and MIDI | All songs, or drop the file on the page |

## Not here

- Two independent voices on one staff. Each voice has a staff of its own; a chord shares one.
- Picking notes that aren't next to each other (⌘-click), and changing the clef in the middle of a voice.
- Tablature, drum staves, figured bass, fingering and other notation for one instrument.
- Page layout beyond line breaks and size: page breaks, margins, moving single signs, fonts.
- Chord symbols are written, not played. Plug-in instruments (VST) and sound libraries aren't supported.
