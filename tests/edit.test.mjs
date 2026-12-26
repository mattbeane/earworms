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
  assert.equal(line(E.written(SONG, sel(16, 24), E.copied(SONG, sel(2, 8)))), "2+4It's 6+2just 12+2a 16+4It's 20+2just");
  assert.equal(line(E.worded(SONG, just, 'jus-')), "2+4It's 6+2jus- 12+2a 16+8port");
});
test('picking and names', () => {
  assert.deepEqual(E.step(SONG, just, 1), sel(12, 14));
  assert.deepEqual(E.stretch(SONG, its, 1), sel(2, 8));
  assert.deepEqual(E.stretch(SONG, sel(2, 8), -1), its);
  assert.deepEqual([E.pickedName(SONG, just), E.pickedName(SONG, rest)], ['F♯3 · 8th', 'Rest · quarter']);
  assert.deepEqual([4, 6, 1].map(E.dotted), [6, 4, null]);
  assert.equal(E.lengthName(5), 'quarter + 16th');
});
