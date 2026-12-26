import test from 'node:test';
import assert from 'node:assert/strict';
import { sorted } from '../web/songs.js';

test('versions follow their song, and the shelf is apart', () => {
  const song = (id, version_of = null, shelved = false) => ({ song: id, version_of, shelved });
  const { shown, shelved } = sorted([song('b2', 'b'), song('a'), song('b'), song('c', null, true), song('c2', 'c')]);
  assert.deepEqual([shown, shelved].map((l) => l.map((s) => s.song).join(' ')), ['a b b2 c2', 'c']);
});
