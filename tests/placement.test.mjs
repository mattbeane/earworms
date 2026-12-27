import test from 'node:test';
import assert from 'node:assert/strict';
import { between, closest, place, shifted, slots, staffPitch, staffStep } from '../web/placement.js';
import { q, shiftVoice } from '../web/edit.js';

test('a note goes where there is room, and only it shrinks', () => {
  const notes = [
    { start: 0, length: 2 },
    { start: 2, length: 2 },
  ];
  assert.deepEqual(place(notes, 0, 1, 2, 16), { start: 1, length: 1, at: 0 });
  for (const start of [2, 3]) assert.equal(place(notes, 0, start, 2, 16), null);
  assert.deepEqual(place(notes, 0, 4, 2, 16), { start: 4, length: 2, at: 1 });
  assert.deepEqual(place(notes, 1, 15, 2, 16), { start: 15, length: 1, at: 1 });
  for (const invalid of [-1, 16]) assert.equal(place(notes, -1, invalid, 1, 16), null);
});
test('pitches for staff lines, ledger lines and sharps match the engraving, in any key', () => {
  for (const [clef, low, high] of [
    ['treble', 64, 77],
    ['bass', 43, 57],
    ['alto', 53, 67],
    ['tenor', 50, 64],
  ]) {
    assert.equal(staffPitch(clef, 0), low);
    assert.equal(staffPitch(clef, 8), high);
    for (const fifths of [-3, 0, 4]) for (let i = -5; i < 14; i++) assert.equal(staffStep(staffPitch(clef, i, fifths), clef, fifths), i);
  }
  assert.equal(staffStep(44, 'bass'), 0);
  assert.equal(staffStep(44, 'bass', -3), 1);
  assert.equal(staffPitch('treble', 0, -3), 63);
  assert.equal(staffPitch('bass', -50), 24);
});
test('time follows uneven engraving, with a nudge for widely spaced notes', () => {
  const anchors = [[0, 5], [2, 105], [3, 128], [16, 388]];
  const x = (t) => between(anchors, t),
    times = slots({ from: 0, to: 16 }, 1);
  assert.deepEqual([0, 1, 2, 3, 4].map(x), [5, 55, 105, 128, 148]);
  assert.deepEqual([closest(times, x, 380), closest(times, x, 75)], [15, 1]);
  const moved = (start, dx) => shifted(times, x, start, dx);
  assert.deepEqual([moved(2, -15), moved(1, 15), moved(2, 3), moved(0, -20), moved(15, 60), moved(0, 143)], [1, 2, 2, 0, 15, 4]);
});
test('a tuplet has places of its own', () => {
  const found = slots({ from: 0, to: 8 }, 2, [{ start: 4, length: 4, n: 3, m: 2 }]);
  assert.deepEqual(found, [0, 2, 4, q(4 + 4 / 3), q(4 + 8 / 3)]);
});
test('the first note takes the melody and its recording along, and the song grows for it', () => {
  const clip = { audio: 'a', at: 0, start: 0, bars: 2, offset: 0 };
  const score = {
    bars: 2,
    parts: [
      { notes: [{ start: 0, length: 2 }, { start: 24, length: 6 }], clips: [clip] },
      { notes: [{ start: 0, length: 4 }], clips: [] },
    ],
  };
  const before = structuredClone(score);
  const later = shiftVoice(score, 0, 2);
  assert.deepEqual(later.parts[0].notes.map((n) => n.start), [2, 26]);
  assert.deepEqual([later.bars, later.parts[0].clips[0].offset], [2, 2]);
  assert.deepEqual(later.parts[1], score.parts[1]);
  assert.deepEqual(shiftVoice(later, 0, 0), before);
  const longer = shiftVoice(score, 0, 6);
  assert.deepEqual([longer.bars, longer.parts[0].clips[0].bars], [3, 3]);
  assert.equal(shiftVoice(score, 0, -1), null);
  assert.equal(shiftVoice(score, 0, 16 * 127), null);
  assert.deepEqual(score, before);
});
