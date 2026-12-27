// Random edits, one after another, printed as scores for the engine to judge (`test_any_edit_is_a_song`).
import * as E from '../web/edit.js';

let seed = +process.argv[2] || 1;
const rnd = (n) => {
  seed = (seed * 1103515245 + 12345) % 2147483648;
  return Math.floor((seed / 2147483648) * n);
};
const any = (list) => list[rnd(list.length)];
const START = {
  title: 'Fuzz',
  bpm: 100,
  bars: 4,
  sections: [{ bar: 1, name: 'A' }],
  parts: [0, 1].map((p) => ({
    clef: 'auto',
    name: 'V' + p,
    clips: p ? [] : [{ audio: 'a'.repeat(32) + '.wav', at: 0, start: 0, bars: 4, offset: 0 }],
    notes: Array.from({ length: 12 }, (_, i) => ({ pitch: 50 + ((i * 5) % 13), start: 4 * i + 2 * p, length: 1 + (i % 3), word: 'w' + i })),
  })),
};
const LENGTHS = [0.5, 1, 1.5, 2, 3, 4, 6, 8, 16];
const COMMANDS = [
  (s, x) => E.transposed(s, x, rnd(5) - 2),
  (s, x) => E.stepped(s, x, rnd(5) - 2),
  (s, x) => E.respelled(s, x),
  (s, x) => E.altered(s, x, rnd(3) - 1),
  (s, x) => E.intervaled(s, x, any([3, 5, -3, 8])),
  (s, x) => E.lasting(s, x, any(LENGTHS), rnd(2) > 0),
  (s, x) => E.scaled(s, x, any([0.5, 2])),
  (s, x) => E.movedTo(s, x, E.q(x.from + rnd(9) - 4), rnd(3) === 0),
  (s, x) => E.tupled(s, x, any([2, 3, 5, 6, 7])),
  (s, x) => E.tied(s, x, any(LENGTHS)),
  (s, x) => E.split(s, x),
  (s, x) => E.written(s, x, [{ pitch: 60 + rnd(9), start: 0, length: any(LENGTHS), word: '' }]),
  (s, x) => E.erased(s, x),
  (s, x) => E.pasted(s, sel(s), E.copied(s, x), 1 + rnd(2)),
  (s, x) => E.repeated(s, x),
  (s, x) => E.insertedBars(s, x, rnd(s.bars + 1), 1 + rnd(2)),
  (s, x) => E.deletedBars(s, x),
  (s, x) => E.duplicatedBars(s, x),
  (s, x) => E.trimmed(s, x),
  (s, x) => E.setMeter(s, x, rnd(s.bars), any([2, 3, 4, 5, 6, 7, 9]), any([4, 8])),
  (s, x) => E.setPickup(s, x, any([0, 2, 4, 8])),
  (s, x) => E.setKey(s, x, rnd(s.bars), rnd(15) - 7, rnd(2) > 0),
  (s, x) => E.setSign(s, x, rnd(s.bars), any([{ start: true }, { end: 2 }, { volta: [1] }, { jump: 'D.C.' }, { mark: 'coda' }, { line: true }])),
  (s, x) => E.repeatedSigns(s, x),
  (s, x) => E.setSection(s, x, rnd(s.bars), any(['', 'B'])),
  (s, x) => E.setChord(s, x, x.from, any(['Am7', 'Bb/D', ''])),
  (s, x) => E.setText(s, x, x.from, any(['softly', ''])),
  (s, x) => E.marked(s, x, any(['staccato', 'fermata', 'trill', 'slide', 'tremolo'])),
  (s, x) => E.loud(s, x, any(['p', 'ff'])),
  (s, x) => E.lined(s, x, any(['slur', 'crescendo', 'diminuendo', '8va'])),
  (s, x) => E.graced(s, x),
  (s, x) => E.flipped(s, x),
  (s, x) => E.worded(s, x, any(['la', 're-']), 1 + rnd(3)),
  (s, x) => E.plain(s, x),
  (s, x) => E.duplicatedVoice(s, x),
  (s, x) => E.movedVoice(s, x, any([1, -1])),
  (s, x) => E.transposedSong(s, x, rnd(7) - 3),
];
function sel(s) {
  const p = rnd(s.parts.length),
    part = s.parts[p];
  if (rnd(3) === 0) return E.pickBars(s, p, rnd(s.parts.length), rnd(s.bars), rnd(s.bars));
  if (rnd(2) && part.notes.length) {
    const one = E.pick(p, any(part.notes));
    return rnd(3) ? one : E.stretch(s, one, 1);
  }
  const from = rnd(Math.floor(E.total(s)));
  return { p, from, to: E.q(Math.min(E.total(s), from + any([1, 2, 4]))) };
}
const out = [];
for (let run = 0; run < 60; run++) {
  let score = structuredClone(START);
  const did = [];
  for (let i = 0; i < 25; i++) {
    const command = any(COMMANDS),
      before = JSON.stringify(score);
    let made = null;
    try {
      made = command(score, sel(score));
    } catch (e) {
      // A refusal is in words. Anything else is a mistake of ours.
      if (e.constructor !== Error) {
        console.error(String(command), did.join('\n'));
        throw e;
      }
    }
    if (JSON.stringify(score) !== before) throw new TypeError('changed what it was given: ' + command);
    if (!made) continue;
    did.push(String(command));
    if (made.score.bars > 24) break;
    score = made.score;
    out.push({ did: did.slice(-3), score, order: E.order(score) });
  }
}
console.log(JSON.stringify(out));
