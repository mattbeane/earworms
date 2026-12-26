export const name = (n) =>
  ['C', 'C♯', 'D', 'D♯', 'E', 'F', 'F♯', 'G', 'G♯', 'A', 'A♯', 'B'][n % 12] + (Math.floor(n / 12) - 1);
const copy = (x) => structuredClone(x);
export function applyWords(notes, text) {
  const words = text.trim().split(/[\s-]+/);
  if (words.length > notes.length)
    throw Error('There are more syllables than notes. Use one syllable per note.');
  notes.forEach((n, i) => (n.word = words[i] || ''));
  return notes;
}
export function parseLine(text, parts, ref, lyrics = '', total = 16) {
  let s = text
    .trim()
    .toLowerCase()
    .replace(/[.,;!?:]/g, ' ')
    .replace(/♯|sharp/g, '#')
    .replace(/♭|flat/g, 'b')
    .replace(/\b(one|two|three|four|five|six|seven|eight)\b/g, (w) =>
      String('one two three four five six seven eight'.split(' ').indexOf(w) + 1),
    )
    .trim();
  const interval = s.match(/\b(octave|fifth|fourth|major third|minor third|semitone|unison)\b/);
  let notes = [];
  if (interval) {
    const which = /\b(first|upper|top)\b/.test(s) ? 0 : /\b(second|lower|bottom)\b/.test(s) ? 1 : ref;
    if (!parts[which]?.notes.length) throw Error('Choose a part to copy first.');
    const amount = {
      octave: 12,
      fifth: 7,
      fourth: 5,
      'major third': 4,
      'minor third': 3,
      semitone: 1,
      unison: 0,
    }[interval[0]];
    const dir = /\b(below|down|lower than|under)\b/.test(s) ? -1 : 1;
    notes = copy(parts[which].notes);
    notes.forEach((n) => (n.pitch += dir * amount));
  } else {
    const pattern = /([a-g])\s*([#b]?)\s*([1-7])(?:\/(1|2|4|8|16)\b)?/g;
    const matches = [...s.matchAll(pattern)];
    const extra = s
      .replace(pattern, '')
      .replace(/\b(and|then|sing|play|notes|add)\b/g, '')
      .trim();
    if (!matches.length || extra)
      throw Error(
        'Use note names with octaves (E3 F#3 G3), or a specific interval such as “a fifth above the first part”.',
      );
    const base = parts[ref]?.notes;
    if (base && base.length !== matches.length)
      throw Error(
        'That part has ' + base.length + ' notes. Choose Free rhythm to use a different count.',
      );
    let t = 0;
    for (const [i, [, key, acc, oct, len]] of matches.entries()) {
      const pitch =
        (Number(oct) + 1) * 12 + 'c d ef g a b'.indexOf(key) + (acc === '#' ? 1 : acc === 'b' ? -1 : 0);
      const length = len ? 16 / Number(len) : 2;
      if (base && len) throw Error('Choose Free rhythm to specify note lengths.');
      notes.push(base ? { ...base[i], pitch } : { pitch, start: t, length, word: '' });
      t += length;
    }
  }
  if (notes.some((n) => n.pitch < 24 || n.pitch > 96 || n.start + n.length > total))
    throw Error('Keep the part within the song and C1–C7. Add bars for a longer line.');
  if (lyrics.trim()) applyWords(notes, lyrics);
  return notes;
}
