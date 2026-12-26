import test from 'node:test';
import assert from 'node:assert/strict';
import { place, staffPitch, staffStep, nearest, interpolate, shifted, shiftVoice } from '../web/placement.js';

test('a sixteenth of space can be carved out without moving the next note', () => {
  const notes = [
    { start: 0, length: 2 },
    { start: 2, length: 2 },
  ];
  assert.deepEqual(place(notes, 0, 1, 2), { start: 1, length: 1, at: 0 });
  assert.equal(place(notes, 0, 2, 2), null);
  assert.equal(place(notes, 0, 3, 2), null);
  assert.deepEqual(place(notes, 0, 4, 2), { start: 4, length: 2, at: 1 });
  assert.deepEqual(place(notes, 1, 15, 2), { start: 15, length: 1, at: 1 });
  assert.deepEqual(notes, [
    { start: 0, length: 2 },
    { start: 2, length: 2 },
  ]);
});
test('insertion preserves the bar and never replaces existing notes', () => {
  const notes = [
    { start: 1, length: 1 },
    { start: 4, length: 2 },
  ];
  assert.deepEqual(place(notes, -1, 0, 4), { start: 0, length: 1, at: 0 });
  assert.deepEqual(place(notes, -1, 2, 8), { start: 2, length: 2, at: 1 });
  for (const invalid of [-1, 1, 2.5, 4, 5, 16]) assert.equal(place(notes, -1, invalid, 1), null);
});
test('pitch for staff lines, ledger lines and sharps matches MusicXML', () => {
  for (const [key, bottom, top] of [
    ['treble', 64, 77],
    ['bass', 43, 57],
    ['alto', 53, 67],
    ['tenor', 50, 64],
  ]) {
    assert.equal(staffPitch(key, 0), bottom);
    assert.equal(staffPitch(key, 8), top);
    for (let i = -5; i < 14; i++) assert.equal(staffStep(staffPitch(key, i), key), i);
  }
  assert.equal(staffStep(44, 'bass'), 0);
  assert.equal(staffPitch('bass', -50), 24);
  assert.equal(staffPitch('treble', 50), 96);
});
test('horizontal movement follows uneven engraving with a small nudge for widely spaced notes', () => {
  const ticks = interpolate({ 0: 5, 2: 105, 3: 128, 16: 388 });
  assert.deepEqual(ticks.slice(0, 5), [5, 55, 105, 128, 148]);
  assert.equal(nearest(ticks, 380), 15);
  assert.equal(nearest(ticks, 75), 1);
  assert.equal(shifted(ticks, 2, -15), 1);
  assert.equal(shifted(ticks, 1, 15), 2);
  assert.equal(shifted(ticks, 2, 3), 2);
  assert.equal(shifted(ticks, 0, -20), 0);
  assert.equal(shifted(ticks, 15, 60), 15);
  assert.equal(shifted(ticks, 0, 143), 4);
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
