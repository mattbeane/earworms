// Every command of the editor, once: the menus, the right-click menu, the search and the keys all come from this list. A command
// is { id, label, menu, keys, run, on (whether it can now), pressed (whether it holds now), point (shown on right-click) }. Keys
// are those of MuseScore where a browser lets a page have them, with others beside them where it doesn't.
import * as E from './edit.js';

const MARKS = [
  ['staccato', 'Staccato', 'shift+s'],
  ['staccatissimo', 'Staccatissimo'],
  ['tenuto', 'Tenuto', 'shift+n'],
  ['accent', 'Accent', 'shift+v'],
  ['marcato', 'Marcato', 'shift+o'],
  ['fermata', 'Fermata'],
  ['breath', 'Breath mark'],
  ['trill', 'Trill'],
  ['mordent', 'Mordent'],
  ['inverted mordent', 'Inverted mordent'],
  ['turn', 'Turn'],
  ['tremolo', 'Tremolo'],
  ['arpeggio', 'Rolled chord'],
  ['slide', 'Slide to the next note'],
];
const TUPLETS = { 2: 'Duplet', 3: 'Triplet', 4: 'Quadruplet', 5: 'Quintuplet', 6: 'Sextuplet', 7: 'Septuplet', 9: 'Nonuplet' };
const LENGTHS = [
  [0.25, '64th note', '1'],
  [0.5, '32nd note', '2'],
  [1, '16th note', '3'],
  [2, '8th note', '4'],
  [4, 'Quarter note', '5'],
  [8, 'Half note', '6'],
  [16, 'Whole note', '7'],
];
export const METERS = ['4/4', '3/4', '2/4', '2/2', '5/4', '6/4', '7/4', '3/8', '5/8', '6/8', '7/8', '9/8', '12/8'];

// `ui` is what the page lends: score() and sel() now, act(command, ...) to make an edit, and the things only it can do.
export function commands(ui) {
  const { act } = ui;
  const sel = () => ui.sel(),
    found = () => (sel() ? E.notesIn(ui.score(), sel()) : []);
  const any = () => !!sel(),
    some = () => found().length > 0,
    has = (test) => () => some() && found().every(test);
  const bars = () => E.barsOf(ui.score(), sel());
  const bar = () => (sel() ? bars()[0] : 0);
  const at = () => found()[0]?.start ?? sel()?.from ?? 0;
  const list = [];
  const add = (menu, id, label, keys, run, more = {}) =>
    list.push({ menu, id, label, keys: keys ? [keys].flat() : [], run, on: any, ...more });

  // ---- Edit
  add('Edit', 'undo', 'Undo', 'mod+z', ui.undo, { on: ui.canUndo });
  add('Edit', 'redo', 'Redo', ['mod+shift+z', 'mod+y'], ui.redo, { on: ui.canRedo });
  add('Edit', 'cut', 'Cut', 'mod+x', () => ui.copy() && act(E.erased), { point: true, rule: true });
  add('Edit', 'copy', 'Copy', 'mod+c', () => ui.copy(), { point: true });
  add('Edit', 'paste', 'Paste', 'mod+v', () => act(E.pasted, ui.clipping()), { on: () => any() && !!ui.clipping(), point: true });
  add('Edit', 'swap', 'Swap with what was copied', 'mod+shift+x', () => {
    const old = ui.clipping();
    if (ui.copy()) act(E.pasted, old);
  }, { on: () => any() && !!ui.clipping() });
  add('Edit', 'repeat', 'Repeat what is picked, right after it', 'r', () => act(E.repeated), { point: true });
  add('Edit', 'repeatTimes', 'Repeat several times…', '', async () => {
    const said = await ui.ask('Repeat', [{ name: 'times', label: 'Times', type: 'number', value: 3, min: 1, max: 32 }]);
    if (said) act(E.repeated, +said.times);
  });
  add('Edit', 'clear', 'Delete what is picked', ['Backspace', 'Delete', '0'], () => act(E.erased), { point: true });
  add('Edit', 'all', 'Select everything', 'mod+a', () => ui.pick(E.pickAll(ui.score())), { on: ui.any, rule: true });
  add('Edit', 'voice', 'Select this voice', 'mod+shift+a', () => ui.pick({ ...E.pickAll(ui.score()), p: sel().p, last: sel().p }));
  add('Edit', 'bars', 'Select the whole measure', '', () => ui.pick(E.pickBars(ui.score(), sel().p, sel().last ?? sel().p, ...bars())), { point: true });
  add('Edit', 'toStart', 'Select to the start', 'mod+shift+Home', () => ui.pick({ ...sel(), from: 0, bars: undefined }));
  add('Edit', 'toEnd', 'Select to the end', 'mod+shift+End', () => ui.pick({ ...sel(), to: E.total(ui.score()), bars: undefined }));
  add('Edit', 'none', 'Select nothing', 'Escape', ui.escape, { on: () => true });
  add('Edit', 'plain', 'Take off all marks', '', () => act(E.plain), { on: some, rule: true });

  // ---- Notes
  add('Notes', 'pencil', 'Write notes', 'n', ui.pencil, { on: () => true, pressed: ui.writing });
  for (const [length, label, key] of LENGTHS)
    add('Notes', 'length' + length, label, key, () => ui.last(length), { on: () => true, rule: length === 0.25 });
  add('Notes', 'dot', 'Dotted', '.', ui.dot, { on: () => true });
  add('Notes', 'halve', 'Twice as fast', 'q', () => act(E.scaled, 0.5), { on: some });
  add('Notes', 'double', 'Twice as slow', 'w', () => act(E.scaled, 2), { on: some });
  add('Notes', 'shorter', 'A 16th shorter', '[', () => ui.nudge(-1));
  add('Notes', 'longer', 'A 16th longer', ']', () => ui.nudge(1));
  add('Notes', 'push', 'New lengths push what follows', '', ui.push, { on: () => true, pressed: ui.pushing });
  add('Notes', 'tie', 'Hold on (tie)', 't', () => act(E.tied, ui.length()), { on: some, rule: true });
  add('Notes', 'untie', 'Take out the tie', 'alt+t', () => act(E.untied, ui.tie()), { on: () => ui.tie() !== undefined, point: true });
  add('Notes', 'split', 'Split in two', '', () => act(E.split), { on: some, point: true });
  for (const [n, label] of Object.entries(TUPLETS))
    add('Notes', 'tuplet' + n, label, ['shift+' + n, 'mod+' + n], () => act(E.tupled, +n), { rule: n === '2' });
  for (const [n, label] of [[2, 'second'], [3, 'third'], [4, 'fourth'], [5, 'fifth'], [6, 'sixth'], [7, 'seventh'], [8, 'octave']])
    add('Notes', 'above' + n, 'Add a ' + label + ' above', 'alt+' + n, () => act(E.intervaled, n) && ui.hear(), { on: some, rule: n === 2 });
  for (const [n, label] of [[3, 'third'], [6, 'sixth'], [8, 'octave']])
    add('Notes', 'below' + n, 'Add a ' + label + ' below', 'alt+shift+' + n, () => act(E.intervaled, -n) && ui.hear(), { on: some });
  add('Notes', 'grace', 'Grace note', '/', () => act(E.graced), { on: some, pressed: has((n) => n.grace?.length), rule: true });
  add('Notes', 'stem', 'Flip the stem', 'x', () => act(E.flipped), { on: some });
  add('Notes', 'keyboard', 'Piano keyboard', 'p', ui.keyboard, { on: () => true, pressed: ui.keyboardShown });

  // ---- Pitch
  add('Pitch', 'up', 'Up a semitone', 'ArrowUp', () => ui.tune(1), { on: some });
  add('Pitch', 'down', 'Down a semitone', 'ArrowDown', () => ui.tune(-1), { on: some });
  add('Pitch', 'octaveUp', 'Up an octave', 'mod+ArrowUp', () => ui.tune(12), { on: some });
  add('Pitch', 'octaveDown', 'Down an octave', 'mod+ArrowDown', () => ui.tune(-12), { on: some });
  add('Pitch', 'stepUp', 'Up a step of the key', 'alt+shift+ArrowUp', () => act(E.stepped, 1) && ui.hear(), { on: some });
  add('Pitch', 'stepDown', 'Down a step of the key', 'alt+shift+ArrowDown', () => act(E.stepped, -1) && ui.hear(), { on: some });
  add('Pitch', 'sharp', 'Sharp', ['shift+=', '+'], () => act(E.altered, 1) && ui.hear(), { on: some, rule: true });
  add('Pitch', 'flat', 'Flat', '-', () => act(E.altered, -1) && ui.hear(), { on: some });
  add('Pitch', 'natural', 'Natural', '=', () => act(E.altered, 0) && ui.hear(), { on: some });
  add('Pitch', 'spell', 'Write it the other way (F♯ or G♭)', 'j', () => act(E.respelled), { on: some });
  add('Pitch', 'transpose', 'Transpose…', '', ui.transpose, { on: ui.any, rule: true });

  // ---- Measures
  add('Measures', 'clearBars', 'Clear the measure', '', () => {
    ui.pick(E.pickBars(ui.score(), sel().p, sel().last ?? sel().p, ...bars()));
    act(E.erased);
  }, { point: true });
  add('Measures', 'duplicate', 'Duplicate the measure', 'mod+d', () => act(E.duplicatedBars), { point: true });
  add('Measures', 'insertBefore', 'Insert a measure before', ['Insert', 'mod+shift+i'], () => act(E.insertedBars, bars()[0], 1), { point: true, rule: true });
  add('Measures', 'insertAfter', 'Insert a measure after', '', () => act(E.insertedBars, bars()[1] + 1, 1), { point: true });
  add('Measures', 'insertMany', 'Insert measures…', '', async () => {
    const said = await ui.ask('Insert measures', [
      { name: 'count', label: 'How many', type: 'number', value: 4, min: 1, max: 64 },
      { name: 'where', label: 'Where', options: [['before', 'Before what is picked'], ['after', 'After it'], ['end', 'At the end']], value: 'after' },
    ]);
    if (said) act(E.insertedBars, { before: bars()[0], after: bars()[1] + 1, end: ui.score().bars }[said.where], +said.count);
  });
  add('Measures', 'append', 'Add a measure at the end', 'mod+b', () => ui.edit(E.insertedBars, ui.score().bars, 1), { on: () => true });
  add('Measures', 'deleteBars', 'Delete the measure, closing the gap', 'mod+Backspace', () => act(E.deletedBars), { point: true });
  add('Measures', 'trim', 'Delete the empty measures at the end', '', () => ui.edit(E.trimmed), { on: () => true });
  add('Measures', 'meter', 'Time signature…', '', async () => {
    const now = E.meterAt(ui.score(), bar());
    const said = await ui.ask('Time signature from measure ' + (bar() + 1), [
      { name: 'meter', label: 'Meter', options: METERS.map((m) => [m, m]), value: now.beats + '/' + now.unit },
    ]);
    if (said) ui.edit(E.setMeter, bar(), ...said.meter.split('/').map(Number));
  }, { on: () => true, rule: true });
  add('Measures', 'key', 'Key signature…', '', async () => {
    const now = E.keyAt(ui.score(), bar());
    const said = await ui.ask('Key from measure ' + (bar() + 1), [
      {
        name: 'key',
        label: 'Key',
        options: [...E.KEYS.map((k, i) => [i - 7 + ' 0', k + ' major']), ...E.MINORS.map((k, i) => [i - 7 + ' 1', k])],
        value: now.fifths + (now.minor ? ' 1' : ' 0'),
      },
    ]);
    if (!said) return;
    const [fifths, minor] = said.key.split(' ').map(Number);
    ui.edit(E.setKey, bar(), fifths, !!minor);
  }, { on: () => true });
  add('Measures', 'tempo', 'Tempo change…', 'alt+shift+t', async () => {
    const now = (ui.score().tempos || []).find((t) => t.bar === bar());
    const said = await ui.ask('Tempo from measure ' + (bar() + 1), [
      { name: 'bpm', label: 'Beats a minute (blank for none)', type: 'number', value: now?.bpm ?? E.tempoAt(ui.score(), bar()), min: 20, max: 300 },
      { name: 'text', label: 'Words', value: now?.text ?? '', placeholder: 'Slower, a tempo…' },
    ]);
    if (said) ui.edit(E.setTempo, bar(), +said.bpm, said.text);
  }, { on: () => true });
  add('Measures', 'pickup', 'Pickup measure…', '', async () => {
    const said = await ui.ask('Pickup: the first measure is only', [
      { name: 'length', label: 'Length', options: [[0, 'A whole measure'], [2, 'An 8th'], [4, 'A quarter'], [6, 'A dotted quarter'], [8, 'A half'], [12, 'A dotted half']], value: ui.score().pickup || 0 },
    ]);
    if (said) ui.edit(E.setPickup, +said.length);
  }, { on: () => true });
  add('Measures', 'swing', 'Swing…', '', async () => {
    const said = await ui.ask('How eighths are played', [
      { name: 'swing', label: 'Feel', options: [[50, 'Straight'], [58, 'Light swing'], [67, 'Swing (triplets)'], [75, 'Hard shuffle']], value: ui.score().swing || 50 },
    ]);
    if (said) ui.set({ swing: +said.swing === 50 ? undefined : +said.swing });
  }, { on: () => true });

  // ---- Marks
  for (const [mark, label, key] of MARKS)
    add('Marks', mark, label, key, () => act(E.marked, mark), { on: some, pressed: has((n) => n.marks?.includes(mark)), rule: mark === 'trill' });
  add('Marks', 'slur', 'Slur', 's', () => act(E.lined, 'slur'), { on: some, rule: true });
  add('Marks', 'crescendo', 'Crescendo', ['shift+,', '<'], () => act(E.lined, 'crescendo'), { on: some });
  add('Marks', 'diminuendo', 'Diminuendo', ['shift+.', '>'], () => act(E.lined, 'diminuendo'), { on: some });
  add('Marks', '8va', 'An octave higher than written (8va)', '', () => act(E.lined, '8va'), { on: some });
  add('Marks', '8vb', 'An octave lower than written (8vb)', '', () => act(E.lined, '8vb'), { on: some });
  for (const d of ['ppp', 'pp', 'p', 'mp', 'mf', 'f', 'ff', 'fff', 'sfz', 'fp'])
    add('Marks', 'dynamic ' + d, 'Dynamic: ' + d, '', () => act(E.loud, d), { on: some, pressed: () => found()[0]?.dynamic === d, rule: d === 'ppp' });

  // ---- Text
  add('Text', 'lyric', 'Lyrics', 'mod+l', () => ui.lyric(1), { on: some });
  add('Text', 'verse', 'Lyrics of another verse…', '', async () => {
    const said = await ui.ask('Lyrics', [{ name: 'verse', label: 'Verse', type: 'number', value: 2, min: 1, max: 8 }]);
    if (said) ui.lyric(+said.verse);
  }, { on: some });
  add('Text', 'chord', 'Chord symbol', ['mod+k', 'shift+k'], () => ui.say('chord', at()), { on: () => true, point: true });
  add('Text', 'text', 'Text', ['mod+t', 'shift+t'], () => ui.say('text', at()), { on: () => true });
  add('Text', 'section', 'Section name', ['mod+m', 'shift+m'], async () => {
    const said = await ui.ask('Section at measure ' + (bar() + 1), [
      { name: 'name', label: 'Name (blank for none)', value: ui.score().sections.find((s) => s.bar === bar())?.name ?? '', placeholder: 'Verse, Bridge, B…' },
    ]);
    if (said) ui.edit(E.setSection, bar(), said.name);
  }, { on: () => true });
  add('Text', 'composer', 'Composer…', '', async () => {
    const said = await ui.ask('Composer', [{ name: 'composer', label: 'Name', value: ui.score().composer ?? '' }]);
    if (said) ui.set({ composer: said.composer || undefined });
  }, { on: () => true });

  // ---- Repeats
  const sign = (patch, which = 0) => () => ui.edit(E.setSign, sel() ? bars()[which] : 0, patch);
  const now = (which = 0) => E.signAt(ui.score(), sel() ? bars()[which] : 0);
  const flip = (field, value, which = 0) => () => sign({ [field]: JSON.stringify(now(which)[field]) === JSON.stringify(value) ? undefined : value }, which)();
  const holds = (field, value, which = 0) => () => any() && JSON.stringify(now(which)[field]) === JSON.stringify(value);
  add('Repeats', 'around', 'Repeat signs around what is picked', '', () => ui.edit(E.repeatedSigns), { point: true });
  add('Repeats', 'repeatStart', 'A repeat starts here', '', flip('start', true), { pressed: holds('start', true) });
  add('Repeats', 'repeatEnd', 'A repeat ends here', '', flip('end', 2, 1), { pressed: () => any() && !!now(1).end });
  add('Repeats', 'times', 'How many times…', '', async () => {
    const said = await ui.ask('Played in all', [{ name: 'end', label: 'Times', type: 'number', value: now(1).end || 2, min: 2, max: 9 }]);
    if (said) sign({ end: +said.end }, 1)();
  });
  const ending = (n) => () => {
    const [a, b] = bars();
    const on = JSON.stringify(E.signAt(ui.score(), a).volta) === JSON.stringify([n]);
    ui.edit((score, s) => {
      let made = { score, sel: s };
      for (let i = a; i <= b; i++) made = E.setSign(made.score, s, i, { volta: on ? undefined : [n], ...(n === 1 && i === b ? { end: on ? undefined : 2 } : {}) });
      return made;
    });
  };
  for (const [n, label] of [[1, 'First ending'], [2, 'Second ending'], [3, 'Third ending']])
    add('Repeats', 'ending' + n, label, '', ending(n), { pressed: holds('volta', [n]), rule: n === 1 });
  for (const [mark, label] of [['segno', 'Segno'], ['coda', 'Coda'], ['to coda', 'To Coda'], ['fine', 'Fine']])
    add('Repeats', mark, label, '', flip('mark', mark, mark === 'fine' || mark === 'to coda' ? 1 : 0), { pressed: holds('mark', mark, mark === 'fine' || mark === 'to coda' ? 1 : 0), rule: mark === 'segno' });
  for (const jump of ['D.C.', 'D.C. al Fine', 'D.C. al Coda', 'D.S.', 'D.S. al Fine', 'D.S. al Coda'])
    add('Repeats', jump, jump, '', flip('jump', jump, 1), { pressed: holds('jump', jump, 1), rule: jump === 'D.C.' });
  add('Repeats', 'doubleLine', 'Double bar line', '', flip('double', true, 1), { pressed: holds('double', true, 1), rule: true });
  add('Repeats', 'line', 'Start a new line of the page here', 'Enter', flip('line', true), { pressed: holds('line', true) });

  // ---- Voices
  add('Voices', 'addVoice', 'Add a voice', '', () => ui.edit(E.addedVoice), { on: () => true });
  add('Voices', 'duplicateVoice', 'Duplicate this voice', '', () => act(E.duplicatedVoice));
  add('Voices', 'voiceUp', 'Move this voice up', '', () => act(E.movedVoice, -1), { on: () => sel()?.p > 0 });
  add('Voices', 'voiceDown', 'Move this voice down', '', () => act(E.movedVoice, 1), { on: () => any() && sel().p < ui.score().parts.length - 1 });
  add('Voices', 'removeVoice', 'Remove this voice', '', () => act(E.removedVoice));
  add('Voices', 'mixer', 'Mixer and sounds…', '', ui.mixer, { on: ui.any, rule: true });

  // ---- Play
  add('Play', 'play', 'Play from what is picked, or stop', 'Space', ui.play, { on: () => true });
  add('Play', 'playStart', 'Play from the start', 'shift+Space', ui.playStart, { on: () => true });
  add('Play', 'loop', 'Loop', 'l', ui.loop, { on: () => true, pressed: ui.looping, rule: true });
  add('Play', 'loopPicked', 'Play only the measures picked', '', ui.loopPicked);
  add('Play', 'metronome', 'Metronome', 'm', ui.metronome, { on: () => true, pressed: ui.ticking });
  add('Play', 'repeats', 'Follow repeats', '', ui.repeats, { on: () => true, pressed: ui.repeating });
  add('Play', 'speed', 'Practice speed…', '', ui.speed, { on: () => true });
  add('Play', 'midi', 'Play notes in from a MIDI keyboard', '', ui.midi, { on: () => true, pressed: ui.midiOn, rule: true });

  add('Play', 'check', 'Sound check: does it come late?', '', ui.check, { on: () => true });

  // ---- File
  add('File', 'new', 'New song', '', ui.newSong, { on: () => true });
  add('File', 'open', 'All songs, and import', 'mod+o', ui.songs, { on: () => true });
  add('File', 'print', 'Print, or save as PDF', 'mod+p', ui.print, { on: ui.any, rule: true });
  for (const [kind, label] of [['musicxml', 'MusicXML, for other notation programs'], ['mid', 'MIDI'], ['wav', 'WAV, as it sounds now'], ['svg', 'SVG picture'], ['png', 'PNG picture']])
    add('File', kind, label, '', () => ui.save(kind), { on: ui.any, rule: kind === 'musicxml' });
  add('File', 'part', 'MusicXML of this voice alone', '', () => ui.save('musicxml', sel().p));
  add('File', 'search', 'Find a command', ['mod+shift+p', '?', 'shift+/'], ui.search, { on: () => true, rule: true });

  // ---- Going about: keys only, and in the search
  add('', 'next', 'Next note', 'ArrowRight', () => ui.go(E.step, 1));
  add('', 'previous', 'Note before', 'ArrowLeft', () => ui.go(E.step, -1));
  add('', 'nextBar', 'Next measure', 'mod+ArrowRight', () => ui.go(E.stepBar, 1));
  add('', 'previousBar', 'Measure before', 'mod+ArrowLeft', () => ui.go(E.stepBar, -1));
  add('', 'more', 'Select the next note too', 'shift+ArrowRight', () => (sel().bars ? ui.go(E.stepBar, 1, true) : ui.go(E.stretch, 1)));
  add('', 'less', 'Select a note less', 'shift+ArrowLeft', () => (sel().bars ? ui.go(E.stepBar, -1, true) : ui.go(E.stretch, -1)));
  add('', 'moreBars', 'Select to the end of the measure, or one more', 'mod+shift+ArrowRight', () => ui.go(E.stepBar, 1, true));
  add('', 'lessBars', 'Select a measure less', 'mod+shift+ArrowLeft', () => ui.go(E.stepBar, -1, true));
  add('', 'voiceBelow', 'Select the voice below too', 'shift+ArrowDown', () => (ui.score().parts.length > 1 ? ui.go(E.stretchVoices, 1) : ui.tune(-12)));
  add('', 'voiceAbove', 'Select a voice less', 'shift+ArrowUp', () => (ui.score().parts.length > 1 ? ui.go(E.stretchVoices, -1) : ui.tune(12)));
  add('', 'later', 'Move a 16th later', 'alt+ArrowRight', () => some() && act(E.movedTo, E.q(at() + 1)));
  add('', 'earlier', 'Move a 16th earlier', 'alt+ArrowLeft', () => some() && act(E.movedTo, E.q(at() - 1)));
  add('', 'laterAlone', 'Move the first note alone, later', 'alt+shift+ArrowRight', () => some() && act(E.movedTo, E.q(at() + 1), true));
  add('', 'earlierAlone', 'Move the first note alone, earlier', 'alt+shift+ArrowLeft', () => some() && act(E.movedTo, E.q(at() - 1), true));
  add('', 'home', 'Go to the first note', ['Home', 'mod+Home'], () => ui.goTo(0), { on: ui.any });
  add('', 'end', 'Go to the last measure', ['End', 'mod+End'], () => ui.goTo(ui.score().bars - 1), { on: ui.any });
  add('', 'goto', 'Go to a measure or section…', 'mod+f', ui.find, { on: ui.any });
  add('', 'zoomIn', 'Larger', ['mod+=', 'mod+shift+='], () => ui.zoom(1), { on: () => true });
  add('', 'zoomOut', 'Smaller', 'mod+-', () => ui.zoom(-1), { on: () => true });
  add('', 'zoomReset', 'As large as at first', 'mod+0', () => ui.zoom(0), { on: () => true });
  return list;
}

// The name of a pressed key as the list has it: "mod+shift+z", "alt+3". Digits and signs go by the key, not by what Option or
// Shift makes of it.
export function keyOf(e) {
  const digit = /^(?:Digit|Numpad)(\d)$/.exec(e.code)?.[1];
  const plain = { Minus: '-', Equal: '=', Period: '.', Comma: ',', Slash: '/', BracketLeft: '[', BracketRight: ']', Space: 'Space' }[e.code];
  const letter = /^Key([A-Z])$/.exec(e.code)?.[1];
  let key = e.key;
  if (digit) key = digit;
  else if (plain && (e.shiftKey || e.altKey || e.key === plain || plain === 'Space')) key = plain;
  else if (e.altKey && letter) key = letter.toLowerCase();
  else if (key.length === 1) key = key.toLowerCase();
  const mods = [(e.metaKey || e.ctrlKey) && 'mod', e.altKey && 'alt', e.shiftKey && 'shift'].filter(Boolean);
  return [...mods, key].join('+');
}
const SHOWN = { mod: '⌘', alt: '⌥', shift: '⇧', ArrowUp: '↑', ArrowDown: '↓', ArrowLeft: '←', ArrowRight: '→', Backspace: '⌫', Delete: '⌦', Enter: '↩', Escape: 'Esc' };
export const keyName = (key) => key.split(/\+(?=.)/).map((k) => SHOWN[k] ?? (k.length === 1 ? k.toUpperCase() : k)).join(key.includes('mod') || key.includes('shift') || key.includes('alt') ? '' : ' ');
