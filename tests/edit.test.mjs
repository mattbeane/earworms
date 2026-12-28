import test from 'node:test';
import assert from 'node:assert/strict';
import * as E from '../web/edit.js';

const SONG = {
  bars: 2,
  parts: [
    {
      clips: [{ audio: 'a', at: 0, start: 0, bars: 2, offset: 0 }],
      notes: [
        { pitch: 54, start: 2, length: 4, word: "It's" },
        { pitch: 54, start: 6, length: 2, word: 'just' },
        { pitch: 48, start: 12, length: 2, word: 'a' },
        { pitch: 52, start: 16, length: 8, word: 'port' },
      ],
    },
  ],
};
const sel = (from, to) => ({ p: 0, from, to });
const line = (made) => made.score.parts[0].notes.map((n) => n.start + '+' + n.length + n.word).join(' ');
const [its, just, rest] = [sel(2, 6), sel(6, 8), sel(8, 12)];

test('a length in place leaves rests and covers notes, or pushes what follows', () => {
  const before = structuredClone(SONG);
  assert.equal(line(E.lasting(SONG, its, 2)), "2+2It's 6+2just 12+2a 16+8port");
  assert.equal(line(E.lasting(SONG, its, 5)), "2+5It's 7+1just 12+2a 16+8port");
  assert.equal(line(E.lasting(SONG, its, 8)), "2+8It's 12+2a 16+8port");
  assert.equal(line(E.lasting(SONG, its, 6, true)), "2+6It's 8+2just 14+2a 18+8port");
  assert.equal(line(E.lasting(SONG, sel(2, 14), 4)), "2+4It's 6+4just 12+4a 16+8port");
  assert.equal(line(E.lasting(SONG, sel(2, 8), 4, true)), "2+4It's 6+4just 14+2a 18+8port");
  const long = E.lasting(SONG, sel(16, 24), 24);
  assert.deepEqual([long.score.bars, long.score.parts[0].clips[0].bars], [3, 3]);
  assert.equal(E.lasting(SONG, its, 4), null);
  assert.deepEqual(SONG, before);
});
test('a rest has a length too', () => {
  assert.equal(line(E.lasting(SONG, rest, 2)), "2+4It's 6+2just 10+4a 16+8port");
  assert.equal(line(E.lasting(SONG, rest, 5)), "2+4It's 6+2just 13+1a 16+8port");
  assert.equal(line(E.lasting(SONG, rest, 2, true)), "2+4It's 6+2just 10+2a 14+8port");
  assert.equal(line(E.lasting(SONG, sel(8, 10), 1, true)), "2+4It's 6+2just 11+2a 15+8port");
  assert.throws(() => E.lasting(SONG, sel(24, 32), 4), /Nothing comes after/);
});
test('notes move between their neighbors, and the first takes the voice along unless alone', () => {
  assert.equal(line(E.movedTo(SONG, just, 5)), "2+3It's 5+2just 12+2a 16+8port");
  assert.equal(line(E.movedTo(SONG, just, 11)), "2+4It's 11+1just 12+2a 16+8port");
  assert.equal(line(E.movedTo(SONG, sel(6, 14), 7)), "2+4It's 7+2just 13+2a 16+8port");
  assert.throws(() => E.movedTo(SONG, just, 12), /taken/);
  const whole = E.movedTo(SONG, its, 0);
  assert.equal(line(whole), "0+4It's 4+2just 10+2a 14+8port");
  assert.equal(whole.score.parts[0].clips[0].offset, -2);
  assert.equal(line(E.movedTo(SONG, its, 0, true)), "0+4It's 6+2just 12+2a 16+8port");
});
test('pitches, words, writing, cutting and pasting', () => {
  assert.deepEqual(E.transposed(SONG, sel(2, 8), 1).score.parts[0].notes.map((n) => n.pitch), [55, 55, 48, 52]);
  assert.throws(() => E.transposed(SONG, its, 60), /C1 to C7/);
  assert.deepEqual(['g', 'C', 'h'].map((l) => E.lettered(SONG, rest, l)), [55, 48, null]);
  const wrote = E.written(SONG, rest, [{ pitch: 55, start: 0, length: 2, word: '' }]);
  assert.equal(line(wrote), "2+4It's 6+2just 8+2 12+2a 16+8port");
  assert.equal(line(E.erased(SONG, sel(2, 8))), '12+2a 16+8port');
  assert.equal(line(E.pasted(SONG, sel(16, 24), E.copied(SONG, sel(2, 8)))), "2+4It's 6+2just 12+2a 16+4It's 20+2just");
  assert.equal(line(E.worded(SONG, just, 'jus-')), "2+4It's 6+2jus- 12+2a 16+8port");
});
test('picking and names', () => {
  assert.deepEqual(E.step(SONG, just, 1), sel(12, 14));
  assert.deepEqual(E.stretch(SONG, its, 1), sel(2, 8));
  assert.deepEqual(E.stretch(SONG, sel(2, 8), -1), its);
  assert.deepEqual([E.pickedName(SONG, just), E.pickedName(SONG, rest)], ['F♯3 · 8th', 'Rest · quarter']);
  assert.deepEqual([4, 6, 1].map(E.dotted), [6, 4, 1.5]);
  assert.equal(E.lengthName(5), 'quarter + 16th');
});

// Three measures of 4/4, one note a beat in the first, sung as one take; a bass under them.
const DEEP = {
  title: 'Deep',
  bpm: 100,
  bars: 3,
  sections: [{ bar: 0, name: 'Verse' }, { bar: 2, name: 'Tag' }],
  chords: [{ at: 0, text: 'Cm7' }, { at: 16, text: 'F7' }],
  parts: [
    {
      clef: 'auto',
      name: 'Lead',
      clips: [{ audio: 'a', at: 0, start: 0, bars: 3, offset: 0 }],
      notes: [
        ...[60, 62, 64, 65].map((pitch, i) => ({ pitch, start: 4 * i, length: 4, word: 'abcd'[i] })),
        { pitch: 67, start: 16, length: 16, word: 'e' },
        { pitch: 72, start: 32, length: 8, word: 'f' },
      ],
    },
    { clef: 'bass', name: 'Bass', clips: [], notes: [0, 16, 32].map((start) => ({ pitch: 36, start, length: 16, word: '' })) },
  ],
};
const sung = (made, p = 0) => made.score.parts[p].notes.map((n) => n.start + '+' + E.q(n.length) + n.word).join(' ');
const clips = (made, p = 0) => made.score.parts[p].clips.map((c) => c.at + '<' + c.start + '+' + c.bars).join(' ');
const bar = (a, b = a, p = 0, last = p) => E.pickBars(DEEP, p, last, a, b);

test('a measure is copied, pasted over another one, and past the end, its singing with it', () => {
  const one = E.copied(DEEP, bar(0));
  assert.equal(one.length, 16);
  const over = E.pasted(DEEP, bar(1), one);
  assert.equal(sung(over), '0+4a 4+4b 8+4c 12+4d 16+4a 20+4b 24+4c 28+4d 32+8f');
  assert.equal(clips(over), '0<0+1 1<0+1 2<2+1');
  assert.deepEqual(over.score.chords.map((c) => c.at + c.text), ['0Cm7', '16Cm7']);
  assert.deepEqual(over.sel, bar(1));
  // Two measures in two voices, to the last one: the song grows.
  const two = E.pasted(DEEP, bar(2), E.copied(DEEP, bar(0, 1, 0, 1)));
  assert.equal(two.score.bars, 4);
  assert.equal(sung(two), '0+4a 4+4b 8+4c 12+4d 16+16e 32+4a 36+4b 40+4c 44+4d 48+16e');
  assert.equal(sung(two, 1), '0+16 16+16 32+16 48+16');
  // A phrase from the middle of a measure to the middle of another keeps its rests.
  const phrase = E.copied(DEEP, { p: 0, from: 6, to: 12 });
  assert.equal(sung(E.pasted(DEEP, { p: 0, from: 20, to: 21 }, phrase)), '0+4a 4+4b 8+4c 12+4d 16+4e 22+4c 32+8f');
  assert.equal(sung(E.repeated(DEEP, { p: 0, from: 0, to: 8 })), '0+4a 4+4b 8+4a 12+4b 16+16e 32+8f');
  assert.equal(sung(E.repeated(DEEP, bar(0), 2)), '0+4a 4+4b 8+4c 12+4d 16+4a 20+4b 24+4c 28+4d 32+4a 36+4b 40+4c 44+4d');
});
test('measures are cleared, put in, taken out and doubled', () => {
  const clear = E.erased(DEEP, bar(0));
  assert.equal(sung(clear), '16+16e 32+8f');
  assert.equal(clips(clear), '1<1+2');
  assert.equal(sung(clear, 1), '0+16 16+16 32+16');
  const roomy = E.insertedBars(DEEP, bar(1), 1, 2);
  assert.equal(sung(roomy), '0+4a 4+4b 8+4c 12+4d 48+16e 64+8f');
  assert.deepEqual([roomy.score.bars, clips(roomy)], [5, '0<0+1 3<1+2']);
  assert.deepEqual(roomy.score.sections.map((s) => s.bar), [0, 4]);
  const gone = E.deletedBars(DEEP, bar(1));
  assert.equal(sung(gone), '0+4a 4+4b 8+4c 12+4d 16+8f');
  assert.deepEqual([gone.score.bars, clips(gone), gone.score.sections.map((s) => s.bar)], [2, '0<0+1 1<2+1', [0, 1]]);
  const twice = E.duplicatedBars(DEEP, bar(0));
  assert.equal(sung(twice, 1), '0+16 16+16 32+16 48+16');
  assert.equal(clips(twice), '0<0+1 1<0+1 2<1+2');
  assert.equal(E.deletedBars(DEEP, bar(0, 2)).score.bars, 1);
  const tail = E.insertedBars(DEEP, null, 3, 4).score;
  assert.equal(tail.bars, 7);
  assert.equal(E.trimmed(tail, null).score.bars, 3);
});
test('a tuplet is made of one value, filled, and undone', () => {
  const made = E.tupled(DEEP, { p: 0, from: 4, to: 8 }, 3);
  assert.deepEqual(made.score.parts[0].tuplets, [{ start: 4, length: 4, n: 3, m: 2 }]);
  assert.equal(made.score.parts[0].notes[1].length, E.q(4 / 3));
  assert.equal(E.lengthName(E.writtenLength(made.score, made.sel, made.score.parts[0].notes[1].length)), '8th');
  const note = [{ pitch: 60, start: 0, length: 2, word: '' }];
  const filled = E.written(E.written(made.score, made.sel, note).score, { p: 0, from: E.q(4 + 8 / 3), to: 8 }, note);
  assert.deepEqual(filled.score.parts[0].notes.slice(1, 4).map((n) => n.start), [4, E.q(4 + 4 / 3), E.q(4 + 8 / 3)]);
  assert.equal(E.q(filled.score.parts[0].notes[3].start + filled.score.parts[0].notes[3].length), 8);
  const back = E.tupled(filled.score, { p: 0, from: 4, to: 5 }, 3);
  assert.equal(back.score.parts[0].tuplets, undefined);
  assert.equal(sung(back).slice(0, 15), '0+4a 4+4b 8+4c ');
  assert.throws(() => E.tupled(DEEP, { p: 0, from: 0, to: 5 }, 3) && E.tupled({ ...DEEP, parts: [{ ...DEEP.parts[0], notes: [] }] }, { p: 0, from: 0, to: 5 }, 3), /one plain value/);
});
test('ties, halves, twice as slow', () => {
  assert.equal(sung(E.tied(DEEP, { p: 0, from: 0, to: 4 }, 2)), '0+6a 6+2b 8+4c 12+4d 16+16e 32+8f');
  const same = structuredClone(DEEP);
  same.parts[0].notes[1].pitch = 60;
  assert.equal(sung(E.tied(same, { p: 0, from: 0, to: 4 }, 2)), '0+8a 8+4c 12+4d 16+16e 32+8f');
  assert.equal(sung(E.split(DEEP, { p: 0, from: 0, to: 4 })).slice(0, 14), '0+2a 2+2 4+4b ');
  assert.equal(sung(E.scaled(DEEP, { p: 0, from: 0, to: 8 }, 0.5)), '0+2a 2+2b 8+4c 12+4d 16+16e 32+8f');
  assert.equal(sung(E.scaled(DEEP, { p: 0, from: 0, to: 8 }, 2)), '0+8a 8+8b 16+16e 32+8f');
});
test('keys spell and step, and the whole song moves with its key and chords', () => {
  const flat = E.setKey(DEEP, null, 0, -3).score;
  assert.deepEqual([63, 68, 66].map((x) => E.name(x, -3)), ['E♭4', 'A♭4', 'G♭4']);
  assert.equal(E.stepped(flat, { p: 0, from: 4, to: 5 }, 1).score.parts[0].notes[1].pitch, 63);
  assert.equal(E.altered(DEEP, { p: 0, from: 0, to: 1 }, 1).score.parts[0].notes[0].pitch, 61);
  const down = E.transposed(DEEP, { p: 0, from: 4, to: 5 }, -1).score.parts[0].notes[1];
  assert.deepEqual([down.pitch, down.spell], [61, 'flat']);
  assert.equal(E.respelled(DEEP, { p: 0, from: 0, to: 1 }).score.parts[0].notes[0].spell, undefined);
  const up = E.transposedSong(flat, null, 2);
  assert.deepEqual([up.score.keys[0].fifths, up.score.chords.map((c) => c.text)], [-1, ['Dm7', 'G7']]);
  assert.equal(up.score.parts[1].notes[0].pitch, 38);
  assert.equal(E.transposedSong(E.transposedSong(DEEP, null, 5).score, null, -5).score.keys, undefined);
});
test('chords, marks, lines, dynamics, verses', () => {
  const one = { p: 0, from: 0, to: 4 };
  assert.deepEqual(E.intervaled(DEEP, one, 3).score.parts[0].notes[0].chord, [64]);
  assert.equal(E.chorded(E.intervaled(DEEP, one, 3).score, one, 64).score.parts[0].notes[0].chord, undefined);
  const dots = E.marked(DEEP, bar(0), 'staccato');
  assert.equal(dots.score.parts[0].notes.filter((n) => n.marks).length, 4);
  assert.deepEqual(E.marked(dots.score, bar(0), 'staccato').score, DEEP);
  assert.deepEqual(E.lined(DEEP, one, 'slur').score.parts[0].spans, [{ kind: 'slur', start: 0, end: 8 }]);
  assert.deepEqual(E.lined(E.lined(DEEP, bar(0), 'crescendo').score, bar(0), 'crescendo').score, DEEP);
  assert.equal(E.loud(DEEP, bar(1), 'p').score.parts[0].notes[4].dynamic, 'p');
  const second = E.worded(DEEP, one, 'oh', 3).score.parts[0].notes[0];
  assert.deepEqual(second.verses, ['', 'oh']);
  assert.equal(E.wordOf(second, 3), 'oh');
  assert.deepEqual(E.plain(dots.score, bar(0)).score, DEEP);
});
test('meters and ways in keep the music in time', () => {
  const waltz = E.setMeter(DEEP, null, 0, 3, 4);
  assert.deepEqual([waltz.score.bars, E.starts(waltz.score)], [4, [0, 12, 24, 36, 48]]);
  assert.equal(sung(waltz), sung({ score: DEEP }));
  assert.equal(E.setMeter(waltz.score, null, 0, 4, 4).score.meters, undefined);
  const mixed = E.setMeter(DEEP, null, 1, 6, 8);
  assert.deepEqual(E.starts(mixed.score).slice(0, 3), [0, 16, 28]);
  assert.equal(E.placeName(mixed.score, 22), '2 · 4');
  const late = E.shiftVoice(E.erased(DEEP, bar(0, 2, 1)).score, 0, 12);
  const way = E.setPickup(late, null, 4);
  assert.deepEqual([way.score.pickup, way.score.parts[0].notes[0].start, E.starts(way.score)[1]], [4, 0, 4]);
  assert.throws(() => E.setPickup(DEEP, null, 4), /notes before/);
  assert.deepEqual(E.setPickup(way.score, null, 0).score.parts[0].notes, late.parts[0].notes);
});
test('repeats, voices, and picking whole measures', () => {
  const on = E.repeatedSigns(DEEP, bar(0, 1));
  assert.deepEqual(on.score.signs, [{ bar: 0, start: true }, { bar: 1, end: 2 }]);
  assert.equal(E.repeatedSigns(on.score, bar(0, 1)).score.signs, undefined);
  assert.equal(E.duplicatedVoice(DEEP, bar(0)).score.parts.length, 3);
  assert.equal(E.movedVoice(DEEP, bar(0), 1).score.parts[1].name, 'Lead');
  assert.equal(E.pickedName(DEEP, bar(0, 1, 0, 1)), 'Measures 1 to 2 in 2 voices');
  assert.deepEqual(E.stepBar(DEEP, bar(0), 1), bar(1));
  assert.deepEqual(E.stepBar(DEEP, bar(0), 1, true), bar(0, 1));
  assert.deepEqual(E.barsOf(DEEP, { p: 0, from: 20, to: 40 }), [1, 2]);
});

test('a tie taken out leaves two notes, the second one picked', () => {
  const score = { bpm: 90, bars: 2, sections: [], parts: [{ name: 'A', clips: [], notes: [{ pitch: 60, start: 12, length: 8, word: 'oh' }] }] };
  const picked = { ...E.pick(0, score.parts[0].notes[0]), tie: 16 };
  const { score: next, sel } = E.erased(score, picked);
  assert.deepEqual(next.parts[0].notes.map((n) => [n.start, n.length, n.word]), [[12, 4, 'oh'], [16, 4, '']]);
  // Taken out as well, the note is only shorter.
  assert.deepEqual(E.erased(next, sel).score.parts[0].notes.map((n) => [n.start, n.length]), [[12, 4]]);
  assert.equal(E.untied(score, picked, 12), null);
});
