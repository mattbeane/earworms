import test from 'node:test';
import assert from 'node:assert/strict';
import { parseLine } from '../web/line.js';
const original = [{ name: 'First', notes: [{ pitch: 48, word: 'test', start: 3, length: 4 }] }];
test('interval copies time and lyric, leaving the source alone', () => {
  const notes = parseLine('an octave above the first part', original, -1);
  assert.deepEqual(notes, [{ pitch: 60, word: 'test', start: 3, length: 4 }]);
  assert.equal(original[0].notes[0].pitch, 48);
  assert.equal(parseLine('A fifth below the first part', original, 0)[0].pitch, 41);
});
test('spoken accidentals and octaves', () => {
  const line = parseLine('f sharp three, B flat two', [], -1);
  assert.deepEqual(
    line.map((n) => n.pitch),
    [54, 46],
  );
  assert.equal(parseLine('c three', original, 0)[0].length, 4);
  assert.equal(parseLine('A4/4', [], -1)[0].length, 4);
});
test('reject invalid requests', () => {
  for (const line of ['D9', 'surprise me', 'C4/1 C4', 'C4/32', ''])
    assert.throws(() => parseLine(line, [], -1));
  assert.throws(() => parseLine('C4 C4', original, 0));
});
