// What a hand does to the notes it picked. Each command answers a new score and what is picked after it, or null when nothing
// changes, and throws in words when the music can't take it. The score given stays as it was. Times are sixteenths.
// Picked is a stretch of one voice, { p, from, to }: a note, a rest (no note starts in it) or several notes.
import { shiftVoice } from './placement.js';
import { name } from './line.js';

const SIGNS = [
  [24, 'dotted whole'],
  [16, 'whole'],
  [12, 'dotted half'],
  [8, 'half'],
  [6, 'dotted quarter'],
  [4, 'quarter'],
  [3, 'dotted 8th'],
  [2, '8th'],
  [1, '16th'],
];
const LETTERS = { c: 0, d: 2, e: 4, f: 5, g: 7, a: 9, b: 11 };
const end = (n) => n.start + n.length;

// A length as musicians say it, tied where no single sign has it: 5 is a quarter + 16th.
export function lengthName(length) {
  const said = [];
  for (let left = length; left > 0; ) {
    const [size, word] = SIGNS.find(([each]) => each <= left);
    said.push(word);
    left -= size;
  }
  return said.join(' + ');
}
// With or without its dot; null where there is no such sign.
export function dotted(length) {
  if ([2, 4, 8, 16].includes(length)) return length * 1.5;
  return [3, 6, 12, 24].includes(length) ? length / 1.5 : null;
}
export const notesIn = (score, { p, from, to }) =>
  score.parts[p]?.notes.filter((n) => n.start >= from && n.start < to) ?? [];
export const pick = (p, n) => ({ p, from: n.start, to: end(n) });

export function step(score, sel, by) {
  const { notes } = score.parts[sel.p];
  const next = by > 0 ? notes.find((n) => n.start >= sel.to) : notes.findLast((n) => n.start < sel.from);
  return next ? pick(sel.p, next) : sel;
}
export function stretch(score, sel, by) {
  if (by > 0) return { ...sel, to: Math.max(sel.to, step(score, sel, 1).to) };
  const inside = notesIn(score, sel);
  return inside.length < 2 ? sel : { ...sel, to: end(inside.at(-2)) };
}

// Clears a stretch of a voice. A note held into it is cut; one that lasts past it goes, or with `tails` comes in after it.
function carve(part, from, to, tails) {
  part.notes = part.notes.flatMap((n) => {
    if (end(n) <= from || n.start >= to) return [n];
    if (n.start < from) return [{ ...n, length: from - n.start }];
    return tails && end(n) > to ? [{ ...n, start: to, length: end(n) - to }] : [];
  });
}
// The song long enough for a voice; a recording that ran to its end still does.
function fit(score, part) {
  part.notes.sort((a, b) => a.start - b.start);
  const bars = Math.max(score.bars, ...part.notes.map((n) => Math.ceil(end(n) / 16)));
  if (bars > 128) throw Error('A song is 128 bars at most.');
  for (const c of part.clips) if (c.at + c.bars === score.bars) c.bars += bars - score.bars;
  score.bars = bars;
}
function changed(score, sel, fn) {
  const next = structuredClone(score);
  const after = fn(next.parts[sel.p], next) || sel;
  fit(next, next.parts[sel.p]);
  return { score: next, sel: after };
}
function checked(pitch) {
  if (pitch < 24 || pitch > 96) throw Error('The range is C1 to C7.');
  return pitch;
}

export function transposed(score, sel, semitones) {
  if (!semitones || !notesIn(score, sel).length) return null;
  return changed(score, sel, (_, next) => {
    for (const n of notesIn(next, sel)) n.pitch = checked(n.pitch + semitones);
  });
}

// What is picked made `length` long. In place, a longer one covers what follows and a shorter note leaves a rest; after a
// changed rest the next note comes in sooner or later and ends where it did. With `push` all that follows moves along.
export function lasting(score, sel, length, push) {
  if (!(length >= 1)) return null;
  const notes = notesIn(score, sel);
  const same = notes.length === 1 ? notes[0].length === length : !notes.length && sel.to - sel.from === length;
  if (same) return null;
  return changed(score, sel, (part, next) => {
    const slide = (after, by) => {
      for (const n of part.notes) if (n.start > after) n.start += by;
    };
    if (!notes.length) {
      const later = part.notes.find((n) => n.start > sel.from);
      if (!later) throw Error('Nothing comes after this rest, so it lasts to the end.');
      // A long rest is drawn as several signs: the whole of it changes by as much as the one picked.
      const by = length - (sel.to - sel.from);
      if (push) slide(sel.from, by);
      else if (by > 0) carve(part, sel.from, later.start + by, true);
      else {
        later.start += by;
        later.length -= by;
      }
      return { ...sel, to: sel.from + length };
    }
    const mine = notesIn(next, sel);
    if (push) {
      let grown = 0;
      for (const n of mine.toReversed()) {
        grown += length - n.length;
        slide(n.start, length - n.length);
        n.length = length;
      }
      return { ...sel, from: mine[0].start, to: mine.length > 1 ? sel.to + grown : end(mine[0]) };
    }
    if (mine.length === 1) {
      const [n] = mine;
      part.notes = part.notes.filter((x) => x !== n);
      carve(part, n.start, n.start + length, true);
      part.notes.push({ ...n, length });
      return { ...sel, from: n.start, to: n.start + length };
    }
    // Several at once never cover each other: each lasts to the next at most.
    for (const n of mine) {
      const after = part.notes.find((x) => x.start > n.start);
      n.length = Math.min(length, (after?.start ?? Infinity) - n.start);
    }
  });
}

// What is picked, starting at `start`. A voice's first note takes the whole voice and its recording along, unless `alone`.
// Any other stays between its neighbors: a note held into it is cut, and it lasts to the next at most.
export function movedTo(score, sel, start, alone = false) {
  const notes = notesIn(score, sel);
  if (!notes.length || start === notes[0].start) return null;
  if (start < 0) throw Error('That would leave the song.');
  const by = start - notes[0].start;
  const all = score.parts[sel.p].notes;
  if (notes[0] === all[0] && !alone) {
    const next = shiftVoice(score, sel.p, start);
    if (!next) throw Error('That would leave the song.');
    return { score: next, sel: { ...sel, from: sel.from + by, to: sel.to + by } };
  }
  const before = all[all.indexOf(notes[0]) - 1];
  const after = all[all.indexOf(notes.at(-1)) + 1];
  if ((before && start <= before.start) || (after && notes.at(-1).start + by >= after.start))
    throw Error('That spot is taken. Move the note that starts there first.');
  return changed(score, sel, (part, next) => {
    const mine = notesIn(next, sel);
    if (before && end(before) > start) part.notes[all.indexOf(before)].length = start - before.start;
    for (const n of mine) n.start += by;
    const last = mine.at(-1);
    if (after) last.length = Math.min(last.length, after.start - last.start);
    return { ...sel, from: start, to: end(last) };
  });
}

// Notes written from `sel.from` on, over what is there.
export function written(score, sel, notes) {
  if (!notes.length) return null;
  return changed(score, sel, (part) => {
    for (const n of notes) {
      const start = sel.from + n.start;
      carve(part, start, start + n.length, false);
      part.notes.push({ ...n, start, pitch: checked(n.pitch) });
    }
    return { ...sel, to: sel.from + end(notes.at(-1)) };
  });
}
export function erased(score, sel) {
  const notes = notesIn(score, sel);
  if (!notes.length) return null;
  return changed(score, sel, (part) => {
    part.notes = part.notes.filter((n) => n.start < sel.from || n.start >= sel.to);
  });
}
export function worded(score, sel, word) {
  const [note] = notesIn(score, sel);
  if (!note || note.word === word) return null;
  return changed(score, sel, (_, next) => {
    notesIn(next, sel)[0].word = word;
  });
}
export function copied(score, sel) {
  const notes = structuredClone(notesIn(score, sel));
  const first = notes[0]?.start;
  for (const n of notes) n.start -= first;
  return notes;
}
// The pitch of a letter nearest what is sung just before: D after C3 is D3.
export function lettered(score, sel, letter) {
  const degree = LETTERS[letter.toLowerCase()];
  if (degree === undefined) return null;
  const { notes } = score.parts[sel.p];
  const near = notes.findLast((n) => n.start < sel.from) ?? notes.find((n) => n.start >= sel.from);
  return degree + 12 * Math.ceil(((near?.pitch ?? 60) - degree) / 12 - 0.5);
}
export function pickedName(score, sel) {
  const notes = notesIn(score, sel);
  if (!notes.length) return 'Rest · ' + lengthName(sel.to - sel.from);
  if (notes.length > 1) return notes.length + ' notes';
  return name(notes[0].pitch) + ' · ' + lengthName(notes[0].length);
}
