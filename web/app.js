import { closest, geometry, place, shifted, slots } from './placement.js';
import * as E from './edit.js';
import { commands, keyName, keyOf } from './commands.js';
import { SOUND_NAMES } from './play.js';
import * as sound from './audio.js';
import { songsPanel } from './songs.js';
import { fullPanel } from './full.js';
import { parseLine, applyWords } from './line.js';
const $ = (id) => document.getElementById(id),
  all = (s) => [...document.querySelectorAll(s)];
const copy = (x) => structuredClone(x);
const el = (tag, props = {}) => Object.assign(document.createElement(tag), props);
const colors = ['#108472', '#d96839', '#5067a1', '#975d94', '#a0881d'];
const query = new URLSearchParams(location.search);
const song = query.get('song') || 'main';
// Shown inside Pi: `app` for its Earworms app, `session` beside a conversation about this song.
const inPi = query.get('in');
const askPi = (earworms, id, steer) => window.parent.postMessage({ earworms, song: id, ...(steer && { steer }) }, '*');
function goTo(id) {
  // A session is about one song: another one has a session of its own.
  if (inPi === 'session' && id !== song) askPi('work', id);
  else location.search = '?song=' + id + (inPi ? '&in=' + inPi : '');
}
const beatName = (t) => E.placeName(score, t);
const total = () => E.total(score);
const fifthsAt = (t) => E.keyAt(score, E.barOf(score, t)).fifths;
const name = (pitch, t = 0, spell = '') => E.name(pitch, fifthsAt(t), spell);
const undo = [],
  redo = [];
let score,
  full,
  about = {},
  revision,
  selection,
  mode = 'takes',
  loop = true,
  solo = null,
  muted = new Set();
let running = false,
  busy = false,
  sending = 0,
  drag = null,
  phase = '',
  tab = 'rec',
  library = [],
  lastTick = -1;
// What only this browser remembers.
const kept = JSON.parse(localStorage.getItem('earworms') || '{}');
const keep = (values) => localStorage.setItem('earworms', JSON.stringify(Object.assign(kept, values)));
let speed = 1;
// Only some bars: those in the fields, counted from 1 and both included, else the measures picked.
function heardBars() {
  const [from, to] = [+$('loopFrom').value || 1, +$('loopTo').value || score.bars];
  if (from > 1 || to < score.bars) return { from: from - 1, to: Math.min(score.bars, Math.max(from, to)) - 1 };
  if (!selection?.bars || !loop) return undefined;
  const [a, b] = E.barsOf(score, selection);
  return b - a + 1 < score.bars ? { from: a, to: b } : undefined;
}
function options() {
  const bars = heardBars();
  return {
    ...{ score, mode, muted, solo, loop, bars, speed, metronome: !!kept.metronome },
    order: !bars && kept.repeats !== false ? E.order(score) : undefined,
  };
}
const setPress = (node, on) => node.setAttribute('aria-pressed', String(on));
function msg(s = '') {
  $('msg').textContent = s;
  $('msg').hidden = !s;
}
function error(e) {
  msg(
    e.name === 'NotAllowedError'
      ? 'Microphone blocked. Allow it for this page, or open this same local address in Chrome. You can also import a voice memo.'
      : e.message,
  );
}
async function request(path, method = 'GET', body) {
  const at = '/api/' + path + (path.includes('?') ? '&' : '?') + 'song=' + song;
  const res = await fetch(at, {
    method,
    body,
    headers: {
      'X-Earworms': 'local',
      'Content-Type': typeof body === 'string' ? 'application/json' : 'application/octet-stream',
    },
  });
  if (!res.ok) {
    const d = await res.json().catch(() => ({}));
    throw Error(
      typeof d.detail === 'string'
        ? d.detail
        : 'Could not save this change. Check note length, range and wording.',
    );
  }
  return res.json();
}
function choices(id, entries, selected) {
  const select = $(id);
  select.replaceChildren(...entries.map(([k, v]) => new Option(v, k)));
  if (entries.some(([k]) => String(k) === String(selected))) select.value = selected;
}
function updateMenus() {
  const entries = score.parts.map((p, i) => [i, 'Match ' + p.name]);
  choices('rhythm', [['free', 'Use my own'], ...entries], $('rhythm').value);
  choices('template', [...entries, [-1, 'Free rhythm']], $('template').value);
}
function paint(data) {
  hidePreview();
  ({ revision, score } = data);
  about = data.about;
  sound.preload(score);
  $('staff').innerHTML = data.svg;
  if (!score.parts.length)
    $('staff').textContent = 'Record a part or choose Write to add a blank staff.';
  $('title').textContent = score.title;
  document.title = score.title + ' · Earworms';
  $('meta').textContent =
    (score.composer ? score.composer + '  /  ' : '') +
    (score.bars === 1 ? 'One bar' : score.bars + ' bars') +
    '  /  ' +
    score.parts.length +
    (score.parts.length === 1 ? ' voice' : ' voices');
  const { beats, unit } = E.meterAt(score, 0);
  $('meter').textContent = beats + '/' + unit;
  const { fifths, minor } = E.keyAt(score, 0);
  $('key').textContent = (minor ? E.MINORS : E.KEYS)[fifths + 7];
  $('bpm').value = score.bpm;
  $('bars').value = score.bars;
  $('heard').hidden = score.bars === 1;
  for (const id of ['loopFrom', 'loopTo']) {
    $(id).max = score.bars;
    if (+$(id).value > score.bars) $(id).value = '';
  }
  $('again').hidden = !about.audio;
  $('version').hidden = !about.version_of;
  $('bpm').disabled = score.parts.some((p) => p.clips.length);
  $('bpm').title = $('bpm').disabled ? 'Tempo locked to the recorded takes' : 'Tempo';
  $('addLabel').textContent = 'Add voice ' + (score.parts.length + 1);
  $('saved').textContent = 'Saved locally';
  $('undo').disabled = !undo.length;
  $('redo').disabled = !redo.length;
  $('dictate').hidden = !data.speech;
  updateMenus();
  paintParts();
  inspect();
  const width = $('staff').querySelector('svg')?.viewBox.baseVal.width || 0;
  $('staff').classList.toggle('long', score.bars > 1);
  $('staff').style.setProperty('--zoom', kept.zoom || 1);
  $('staff').style.setProperty(
    '--staffwidth',
    Math.max(
      268,
      Math.round(width * (score.bars > 1 ? 0.38 : matchMedia('(max-width:600px)').matches ? 0.43 : 0.52)),
    ) *
      (kept.zoom || 1) +
      'px',
  );
  requestAnimationFrame(() => {
    lineUp();
    placeHandle();
  });
  lastTick = -1;
}
// Edits show at once and are sent in turn: a key held down is faster than the engraving.
let queue = Promise.resolve(),
  epoch = 0;
function save(next, sel = selection, history = 'push') {
  if (busy) return Promise.resolve(false);
  msg();
  if (auditioning) stop();
  const prior = score,
    was = [[...undo], [...redo]],
    mine = epoch;
  if (JSON.stringify(next) === JSON.stringify(prior)) {
    selection = sel;
    inspect();
    return Promise.resolve(true);
  }
  $('saved').textContent = 'Saving…';
  if (history === 'undo') redo.push(undo.pop() && prior);
  else {
    if (history === 'redo') redo.pop();
    else redo.length = 0;
    remember(prior);
  }
  if (prior.parts.length !== next.parts.length) {
    muted.clear();
    solo = null;
  }
  score = next;
  selection = sel;
  sending++;
  inspect();
  const turn = queue.then(async () => {
    try {
      // One before it was refused: this one was made on music that never was.
      if (mine !== epoch) return false;
      const data = await request('score', 'PUT', JSON.stringify({ score: next, revision }));
      revision = data.revision;
      if (sending === 1) {
        paint(data);
        if (running) await start();
      }
      return true;
    } catch (e) {
      epoch++;
      undo.splice(0, undo.length, ...was[0]);
      redo.splice(0, redo.length, ...was[1]);
      const data = await request('score').catch(() => null);
      if (data) paint(data);
      $('saved').textContent = 'Not saved';
      error(e);
      return false;
    } finally {
      sending--;
    }
  });
  queue = turn;
  return turn;
}
function remember(prior) {
  undo.push(prior);
  if (undo.length > 80) undo.shift();
}
function edit(fn, sel = selection) {
  const next = copy(score);
  fn(next, selection ? E.notesIn(next, selection)[0] : null);
  return save(next, sel);
}
// A command of edit.js on what is picked; with `change`, one that needs nothing picked. Answers whether it changed anything.
function act(command, ...args) {
  return !!selection && change(command, ...args);
}
function change(command, ...args) {
  if (busy) return false;
  try {
    const made = command(score, selection, ...args);
    if (made) save(made.score, made.sel);
    return !!made;
  } catch (e) {
    error(e);
    inspect();
    return false;
  }
}
$('undo').onclick = () => undo.length && save(undo.at(-1), selection, 'undo');
$('redo').onclick = () => redo.length && save(redo.at(-1), selection, 'redo');
$('title').onkeydown = (e) => {
  if (e.key === 'Enter') {
    e.preventDefault();
    $('title').blur();
  }
};
$('title').onblur = () => {
  const title = $('title').textContent.trim().slice(0, 96) || 'Untitled';
  if (score.title !== title) edit((s) => (s.title = title));
  else $('title').textContent = title;
};
$('bpm').onchange = () =>
  edit((s) => (s.bpm = Math.max(45, Math.min(200, Math.round(10 * +$('bpm').value) / 10))));
$('bars').onchange = () => {
  const bars = Math.max(1, Math.min(128, Math.round(+$('bars').value) || 1));
  if (bars > score.bars) return change(E.insertedBars, score.bars, bars - score.bars);
  // Never cut music off by typing a number.
  const end = E.starts(score)[bars];
  const used = score.parts.some(
    (p) => p.notes.some((n) => n.start + n.length > end + 1e-6) || p.clips.some((c) => (c.at + c.bars) * 16 > end + 1e-6),
  );
  if (used) {
    $('bars').value = score.bars;
    msg('There is music after bar ' + bars + '. Delete those measures to make the song shorter.');
  } else if (bars < score.bars) change(E.deletedBars, [bars, score.bars - 1]);
};
function paintParts() {
  $('parts').replaceChildren();
  score.parts.forEach((p, i) => {
    const track = el('div', { className: 'track' });
    track.style.setProperty('--color', colors[i % 5]);
    const title = el('input', { value: p.name, title: 'Rename part', maxLength: 24 });
    title.setAttribute('aria-label', 'Voice ' + (i + 1) + ' name');
    title.onchange = () => edit((s) => (s.parts[i].name = title.value.trim() || p.name));
    title.onkeydown = (e) => {
      if (e.key === 'Enter') title.blur();
    };
    const controls = el('div');
    for (const [key, text, pressed] of [
      ['M', 'Mute', muted.has(i)],
      ['S', 'Solo', solo === i],
      ['×', 'Remove', false],
    ]) {
      const b = el('button', {
        textContent: key,
        title: text + ' ' + p.name,
        className: key === '×' ? 'del' : '',
      });
      b.setAttribute('aria-label', b.title);
      if (key !== '×') setPress(b, pressed);
      b.onclick = () => {
        if (key === '×') {
          if (confirm('Remove ' + p.name + ' from the score? You can undo this.'))
            edit((s) => s.parts.splice(i, 1), null);
          return;
        }
        if (key === 'S') solo = solo === i ? null : i;
        else if (muted.has(i)) muted.delete(i);
        else muted.add(i);
        paintParts();
        lineUp();
        if (running) start();
      };
      controls.append(b);
    }
    const clef = el('select', { className: 'clef-select', title: 'Change clef without transposing' });
    clef.setAttribute('aria-label', 'Clef for ' + p.name);
    const resolved = all('#staff .staff')[i]?.dataset.clef;
    for (const value of ['auto', 'treble', 'bass', 'alto', 'tenor']) {
      const label = value[0].toUpperCase() + value.slice(1);
      clef.add(
        new Option(
          value === 'auto' && resolved && !matchMedia('(max-width:600px)').matches
            ? 'Auto · ' + resolved
            : label,
          value,
        ),
      );
    }
    clef.value = p.clef || 'auto';
    clef.onchange = () => edit((s) => (s.parts[i].clef = clef.value));
    track.append(title, controls, clef);
    $('parts').append(track);
  });
}
function lineUp() {
  const origin = $('parts').getBoundingClientRect().top;
  all('#staff .staff[data-bar="0"]').forEach((s, i) => {
    const middle = s.querySelectorAll(':scope > path')[2];
    if (middle && $('parts').children[i])
      $('parts').children[i].style.top = middle.getBoundingClientRect().top - origin + 8 + 'px';
  });
}
new ResizeObserver(() => {
  lineUp();
  if (score) placeHandle();
}).observe($('surface'));
// The one note that is picked, if it is one.
const current = () => {
  const found = selection ? E.notesIn(score, selection) : [];
  return found.length === 1 && (selection.last ?? selection.p) === selection.p ? found[0] : null;
};
let push = false,
  pencil = false,
  // The length the pencil and the keyboard write next, on paper.
  entry = 4,
  verse = 1;
const undot = (length) => ([0.75, 1.5, 3, 6, 12, 24].includes(length) ? length / 1.5 : length);
// A stretch as long as it looks: a triplet's eighth is an 8th.
const onPaper = (length) => E.writtenLength(score, selection, length);
function inspect() {
  if (selection && (!score.parts[selection.p] || selection.from >= total())) selection = null;
  if (selection?.last >= score.parts.length) selection.last = score.parts.length - 1;
  if (selection?.to > total()) selection = { ...selection, to: total() };
  const n = current(),
    found = selection ? E.notesIn(score, selection) : [],
    rest = selection && !found.length && !selection.bars;
  const last = selection?.last ?? selection?.p;
  if (selection?.tie !== undefined || document.querySelector('#staff .tie.sel'))
    for (const t of ties()) t.arc.classList.toggle('sel', !!selection && t.at === selection.tie && t.p === selection.p);
  all('#staff [data-start]').forEach((e) =>
    e.classList.toggle(
      'sel',
      !!selection &&
        +e.dataset.part >= selection.p &&
        +e.dataset.part <= last &&
        +e.dataset.start >= selection.from - 1e-6 &&
        +e.dataset.start < selection.to - 1e-6,
    ),
  );
  $('selection').textContent = selection?.tie !== undefined
    ? 'Tie  /  Delete makes two notes of it, Delete again takes the second one out'
    : selection
    ? (last > selection.p ? '' : score.parts[selection.p].name + '  /  ') +
      E.pickedName(score, selection) +
      (selection.bars ? '' : '  /  ' + beatName(found[0]?.start ?? selection.from))
    : 'Select a note, a rest or a measure to edit';
  for (const id of ['up', 'down']) $(id).disabled = !found.length;
  $('remove').disabled = !selection;
  $('lyric').disabled = $('start').disabled = !n;
  $('length').disabled = !n && !rest;
  $('lyric').value = n ? E.wordOf(n, verse) : '';
  $('lyricLabel').textContent = verse === 1 ? 'Lyric' : 'Lyric, verse ' + verse;
  $('pitch').value = n ? name(n.pitch, n.start, n.spell) + (n.chord ? ' +' + n.chord.length : '') : '–';
  const part = selection ? score.parts[selection.p] : null,
    i = n ? part.notes.indexOf(n) : -1;
  choices(
    'start',
    n
      ? timesOf(selection.p, 1)
          .concat(n.start)
          .sort((a, b) => a - b)
          .filter((t, k, list) => t !== list[k - 1] && (i === 0 || place(part.notes, i, t, n.length, total())))
          .map((t) => [t, beatName(t)])
      : [['', '–']],
    n?.start,
  );
  const length = n ? onPaper(n.length) : rest ? onPaper(selection.to - selection.from) : 0;
  choices(
    'length',
    length
      ? [...new Set([0.25, 0.5, 1, 1.5, 2, 3, 4, 6, 8, 12, 16, 24, length])]
          .sort((a, b) => a - b)
          .map((j) => [j, duration(j)])
      : [['', '–']],
    length,
  );
  const shown = pencil
    ? entry
    : length || (found.length && found.every((x) => x.length === found[0].length) ? found[0].length : selection ? 0 : entry);
  all('[data-length-key]').forEach((b) => setPress(b, undot(shown) === +b.dataset.lengthKey));
  setPress($('dot'), undot(shown) !== shown);
  $('dot').disabled = !E.dotted(shown);
  $('undo').disabled = !undo.length;
  $('redo').disabled = !redo.length;
  placeHandle();
  placeRange();
  refreshCommands();
}
// Every place a note of a voice may start on.
const timesOf = (p, grid) =>
  E.starts(score)
    .slice(0, -1)
    .flatMap((from, b, list) => slots({ from, to: list[b + 1] ?? total() }, grid, score.parts[p].tuplets));
function heard(sel = selection) {
  const [n] = sel ? E.notesIn(score, sel) : [];
  if (n && !running) sound.ping(n.pitch, score.parts[sel.p].sound);
  return true;
}
function tune(delta) {
  if (act(E.transposed, delta)) heard();
}
// A new length for what is picked, and for the next note written. With the pencil up only for the next.
function last(length) {
  entry = length;
  if (selection && !pencil) act(E.lasting, length, push);
  inspect();
}
$('up').onclick = () => tune(1);
$('down').onclick = () => tune(-1);
all('[data-length-key]').forEach((b) => (b.onclick = () => last(+b.dataset.lengthKey)));
const lengthNow = () => onPaper(current()?.length ?? (E.notesIn(score, selection)[0]?.length || selection.to - selection.from));
const dot = () => {
  const length = E.dotted(pencil || !selection ? entry : lengthNow());
  if (length) last(length);
};
$('dot').onclick = dot;
$('push').onclick = () => {
  push = !push;
  setPress($('push'), push);
  refreshCommands();
};
function setPencil(on) {
  pencil = on;
  setPress($('pencil'), on);
  $('scroll').classList.toggle('writing', on);
  if (!on) hidePreview();
  inspect();
}
$('pencil').onclick = () => setPencil(!pencil);
$('triplet').onclick = () => act(E.tupled, 3);
$('tie').onclick = () => act(E.tied, entry);
// The keys stay with the staff when a button of the inspector is pressed.
$('inspector').onmousedown = $('menus').onmousedown = (e) => {
  if (e.target.closest('button')) e.preventDefault();
};
const sing = (on) => {
  const word = $('lyric').value.trim();
  act(E.worded, word, verse);
  if (on) {
    selection = E.step(score, selection, on);
    inspect();
    $('lyric').select();
  }
};
$('lyric').onchange = () => sing(0);
// As in notation programs: Space goes on to the next note, a hyphen says the word does too, Return to the next verse.
$('lyric').onkeydown = (e) => {
  if (e.key === 'Escape') e.target.blur();
  else if (e.key === 'Enter') {
    if (!e.shiftKey) return e.target.blur();
    sing(0);
    verse = Math.min(8, verse + 1);
    inspect();
    e.target.select();
  } else if (e.key === ' ' || (e.key === '-' && e.target.value.trim())) {
    if (e.key === '-') e.target.value = e.target.value.trim() + '-';
    sing(e.shiftKey ? -1 : 1);
  } else return;
  e.preventDefault();
};
$('length').onchange = () => last(+$('length').value);
$('start').onchange = () => act(E.movedTo, +$('start').value);
$('remove').onclick = () => act(E.erased);

function duration(length) {
  const said = E.lengthName(length);
  return said[0].toUpperCase() + said.slice(1);
}

// The handle at the end of the one note or rest that is picked, dragged for its length.
const handle = el('div', { id: 'handle', hidden: true, title: 'Drag for its length' });
const ranges = el('div', { id: 'ranges' });
$('scroll').append(ranges, handle);
const staffOf = (p, bar) => document.querySelector('#staff .staff[data-part="' + p + '"][data-bar="' + bar + '"]');
const gridOf = (staff) => geometry(staff, E.keyAt(score, +staff.dataset.bar).fifths);
// Where a point of the page is in the scrolling sheet.
const inSheet = () => {
  const box = $('scroll').getBoundingClientRect();
  return [$('scroll').scrollLeft - box.left, $('scroll').scrollTop - box.top];
};
function placeHandle() {
  const one = selection && !selection.bars && (selection.last ?? selection.p) === selection.p && E.notesIn(score, selection).length < 2;
  const ends = one && staffOf(selection.p, E.barOf(score, selection.to - 1e-4)),
    starts = one && staffOf(selection.p, E.barOf(score, selection.from));
  handle.hidden = !ends || !starts;
  if (handle.hidden) return;
  const [a, b] = [gridOf(starts), gridOf(ends)],
    [dx, dy] = inSheet(),
    x = b.x(selection.to);
  // On a line of its own when what it ends began on the line before.
  const from = a.top === b.top ? a.x(selection.from) : b.x(b.from);
  handle.style.left = x + dx + 'px';
  // Clear of the chord symbols and texts there.
  const over = selection.p === 0 && [...(score.chords || []), ...(score.texts || [])].some((c) => c.at >= b.from && c.at < b.to);
  handle.style.top = b.top - (over ? 7.5 : 2.4) * b.gap + dy + 'px';
  handle.style.setProperty('--reach', Math.max(0, x - from) + 'px');
}
// A ground under a stretch of several notes, voices or measures, bar by bar.
function placeRange() {
  const last = selection?.last ?? selection?.p;
  const shown = selection && (selection.bars || last > selection.p || E.notesIn(score, selection).length > 1);
  if (!shown) return ranges.replaceChildren();
  const [dx, dy] = inSheet(),
    [a, b] = E.barsOf(score, selection);
  const boxes = [];
  for (let bar = a; bar <= b; bar++) {
    const [top, base] = [staffOf(selection.p, bar), staffOf(last, bar)].map((x) => x && gridOf(x));
    if (!top || !base) continue;
    const left = selection.from <= top.from + 1e-6 ? top.left : top.x(selection.from) - 1.2 * top.gap;
    const right = selection.to >= top.to - 1e-6 ? top.right : top.x(selection.to) - 1.2 * top.gap;
    const box = el('div');
    box.style.cssText = `left:${left + dx}px;top:${top.top - 1.5 * top.gap + dy}px;width:${Math.max(4, right - left)}px;height:${base.base - top.top + 3 * top.gap}px`;
    boxes.push(box);
  }
  ranges.replaceChildren(...boxes);
}

const bubble = el('div', { id: 'bubble', hidden: true });
const marker = el('div', { id: 'marker', hidden: true });
document.body.append(bubble, marker);
function hidePreview() {
  bubble.hidden = marker.hidden = true;
}
function preview(grid, start, pitch, text, ok = true) {
  const x = grid.x(start),
    y = grid.yAt(pitch);
  marker.hidden = bubble.hidden = false;
  marker.classList.toggle('blocked', !ok);
  marker.style.left = x + 'px';
  marker.style.top = y + 'px';
  marker.style.fontSize = grid.gap + 'px';
  bubble.textContent = text;
  bubble.style.left =
    Math.max(4, Math.min(innerWidth - bubble.offsetWidth - 4, x - bubble.offsetWidth / 2)) + 'px';
  bubble.style.top = Math.max(4, Math.min(y, grid.top) - 38) + 'px';
}

// SVG whitespace belongs to the outer SVG. Choose the nearest staff, never
// a different voice just because its ledger lines reach into this space.
function insertion(e) {
  if (e.target.closest('.note,.rest,.clef,.keySig,.meterSig,.barLine,.tie,#handle')) return;
  const staff = staffAt(e.clientX, e.clientY);
  if (!staff) return;
  const p = +staff.dataset.part,
    grid = gridOf(staff);
  if (
    Math.abs(e.clientY - grid.center) > 4.5 * grid.gap ||
    e.clientX < grid.left - grid.gap ||
    e.clientX > grid.right + grid.gap
  )
    return;
  // On a grid as fine as the note is short.
  const { tuplets } = score.parts[p],
    start = closest(slots(grid, entry % 2 ? (entry % 1 ? 0.5 : 1) : 2, tuplets), grid.x, e.clientX);
  return { p, grid, start, pitch: grid.pitchAt(e.clientY) };
}

// The staff nearest a point: of one voice only, for a note being dragged in time.
function staffAt(x, y, part) {
  const away = (s) => {
    const r = s.querySelectorAll(':scope > path')[2].getBoundingClientRect();
    return Math.abs(r.top - y) + 4 * Math.max(0, r.left - x, x - r.right);
  };
  const staves = all('#staff .staff' + (part === undefined ? '' : '[data-part="' + part + '"]'));
  if (!staves.length) return null;
  return staves.reduce((best, s) => (away(s) < away(best) ? s : best));
}

// A note written at a place, over what is there; the next one goes after it.
function write(at, pitch) {
  if (!running) sound.ping(pitch, score.parts[at.p].sound);
  selection = at;
  return act(E.written, [{ pitch, start: 0, length: entry, word: '' }]);
}
// The note or rest a press is for: the one under it, else the nearest within reach. A notehead is a few pixels wide, and a
// press beside it is meant for it. A note is sooner meant than a rest.
let spots = null;
function signNear(e) {
  const on = e.target.closest?.('.note');
  if (on) return on;
  if (e.target === handle || e.target.closest?.('.clef,.keySig,.meterSig,input')) return null;
  const box = $('staff').getBoundingClientRect();
  // Where the signs are is asked of the page once for each engraving and size.
  if (spots?.svg !== $('staff').firstChild || spots.width !== box.width) {
    spots = { svg: $('staff').firstChild, width: box.width, all: [] };
    for (const sign of all('#staff .note[data-start], #staff .rest[data-start]')) {
      const r = (sign.querySelector('.notehead') || sign.querySelector('use') || sign).getBoundingClientRect();
      const rest = sign.matches('.rest');
      spots.all.push({ sign, rest, left: r.left - box.left, right: r.right - box.left, top: r.top - box.top, bottom: r.bottom - box.top });
    }
  }
  const x = e.clientX - box.left,
    y = e.clientY - box.top,
    reach = e.pointerType === 'touch' ? 20 : 11;
  let best = null;
  for (const s of spots.all) {
    // Up and down there is nothing else to hit: reach further there.
    const dx = Math.max(s.left - x, 0, x - s.right),
      dy = Math.max(s.top - y, 0, y - s.bottom) / 1.6;
    const away = Math.hypot(dx, dy) + (s.rest ? 4 : 0);
    if (away <= reach && (!best || away < best.away)) best = { sign: s.sign, away };
  }
  return best?.sign ?? e.target.closest?.('.rest') ?? null;
}
// The arcs, each with its note and the time of the head it leads to. The engraving draws them without saying whose they are:
// that is told from where they end, or, for one that runs off the end of a line, from where it starts.
let arcs = null;
function ties() {
  const box = $('staff').getBoundingClientRect();
  if (arcs?.svg === $('staff').firstChild && arcs.width === box.width) return arcs.all;
  const heads = all('#staff .note[data-index]').map((sign) => {
    const r = (sign.querySelector('.notehead') || sign).getBoundingClientRect();
    return { p: +sign.dataset.part, i: +sign.dataset.index, at: +sign.dataset.start, r };
  });
  const found = [];
  for (const arc of all('#staff .tie')) {
    const r = arc.getBoundingClientRect();
    let best = null;
    for (const h of heads) {
      const n = score.parts[h.p].notes[h.i],
        off = Math.abs((r.top + r.bottom) / 2 - (h.r.top + h.r.bottom) / 2),
        reach = h.r.width;
      if (off > 4 * h.r.height) continue;
      const into = Math.abs(h.r.left - r.right),
        from = Math.abs(h.r.right - r.left);
      if (h.at > n.start && into < reach && (!best || into + off < best.away)) best = { away: into + off, p: h.p, n, at: h.at };
      const next = heads.find((k) => k.p === h.p && k.i === h.i && k.at > h.at);
      if (next && from < reach && (!best || from + off + reach < best.away)) best = { away: from + off + reach, p: h.p, n, at: next.at };
    }
    if (best) found.push({ arc, p: best.p, n: best.n, at: best.at, left: r.left - box.left, right: r.right - box.left, top: r.top - box.top, bottom: r.bottom - box.top });
  }
  arcs = { svg: $('staff').firstChild, width: box.width, all: found };
  return found;
}
// The tie a press is for: on its arc, or a few pixels off it, but not on a note.
function tieNear(e) {
  if (e.target === handle || e.target.closest?.('.note,.clef,.keySig,.meterSig,input')) return null;
  const box = $('staff').getBoundingClientRect(),
    x = e.clientX - box.left,
    y = e.clientY - box.top;
  return ties().find((t) => x >= t.left - 1 && x <= t.right + 1 && y >= t.top - 4 && y <= t.bottom + 4) ?? null;
}
const pressedOf = (sign) => {
  const p = +sign.dataset.part,
    n = score.parts[p]?.notes[+sign.dataset.index],
    start = +sign.dataset.start;
  return [n ? E.pick(p, n) : { p, from: start, to: E.q(start + +sign.dataset.length) }, n];
};
// The measure under a point, in the voice there.
function barUnder(e) {
  const staff = staffAt(e.clientX, e.clientY);
  if (!staff) return null;
  const grid = gridOf(staff);
  if (e.clientY < grid.top - 5 * grid.gap || e.clientY > grid.base + 5 * grid.gap || e.clientX < grid.left - 4 || e.clientX > grid.right + 4) return null;
  return E.pickBars(score, +staff.dataset.part, +staff.dataset.part, grid.bar);
}

$('scroll').onpointerdown = (e) => {
  if (e.button !== 0 || !e.isPrimary || busy || drag || e.ctrlKey) return;
  const staff = e.target.closest('.staff');
  if (e.target.closest('.clef')) {
    const picker = all('.clef-select')[+staff.dataset.part];
    picker.focus();
    picker.showPicker?.();
    return;
  }
  if (e.target.closest('.keySig,.meterSig') && staff) {
    selection = E.pickBars(score, +staff.dataset.part, +staff.dataset.part, +staff.dataset.bar);
    inspect();
    return run(e.target.closest('.keySig') ? 'key' : 'meter');
  }
  const tie = pencil ? null : tieNear(e);
  if (tie) {
    e.preventDefault();
    document.activeElement.blur();
    msg();
    selection = { ...E.pick(tie.p, tie.n), tie: tie.at };
    return inspect();
  }
  const byHandle = e.target === handle,
    sign = pencil ? e.target.closest('.note,.rest') : signNear(e);
  e.preventDefault();
  document.activeElement.blur();
  hidePreview();
  msg();
  const origin = { x: e.clientX, y: e.clientY, id: e.pointerId };
  if (byHandle) {
    drag = { ...origin, sel: selection, axis: 'length', end: selection.to };
  } else if (pencil && !sign?.matches('.note')) {
    const spot = insertion(e) ?? (sign && { p: +sign.dataset.part, start: +sign.dataset.start, pitch: gridOf(sign.closest('.staff')).pitchAt(e.clientY) });
    if (spot && write({ p: spot.p, from: spot.start, to: E.q(spot.start + entry) }, spot.pitch)) inspect();
    return;
  } else if (sign) {
    const [pressed, n] = pressedOf(sign);
    if (e.shiftKey && selection) {
      selection = E.joined(selection, pressed);
      inspect();
      return;
    }
    // A press on one of several picked notes takes hold of them all.
    const several =
      selection &&
      pressed.p >= selection.p &&
      pressed.p <= (selection.last ?? selection.p) &&
      pressed.from >= selection.from &&
      pressed.to <= selection.to &&
      E.notesIn(score, selection).length > 1;
    // Heard first: everything else can wait a few thousandths of a second.
    if (n) heard(pressed);
    if (!several) selection = pressed;
    inspect();
    if (!n) return;
    // A note tied over a barline moves by its first notehead's bar.
    const lead = several ? n : E.notesIn(score, selection)[0];
    drag = { ...origin, sel: selection, grid: gridOf(staffOf(pressed.p, E.barOf(score, lead.start))), lead, p: pressed.p, by: 0, start: lead.start };
  } else {
    // Open staff: its measure, and from there a stretch of notes when dragged.
    const under = barUnder(e);
    if (e.shiftKey && selection && under) {
      selection = E.joined(selection.bars ? selection : E.pickBars(score, selection.p, selection.last ?? selection.p, ...E.barsOf(score, selection)), under);
      inspect();
      return;
    }
    selection = under;
    inspect();
    if (!under) return;
    drag = { ...origin, sel: under, axis: 'range', first: timeAt(e, under.p) };
  }
  $('scroll').setPointerCapture(e.pointerId);
};
// The sixteenth nearest a point on a voice's staves.
function timeAt(e, p, ends = false) {
  const grid = gridOf(staffAt(e.clientX, e.clientY, p));
  const times = slots(grid, 1, score.parts[p].tuplets);
  return closest(ends ? [...times.slice(1), grid.to] : times, grid.x, e.clientX);
}

let hovered = null;
$('scroll').onpointermove = (e) => {
  if (!drag) {
    if (busy || e.pointerType === 'touch') return hidePreview();
    // Which one a press would be for.
    const near = pencil ? null : (tieNear(e)?.arc ?? signNear(e));
    if (near !== hovered) {
      hovered?.classList.remove('near');
      near?.classList.add('near');
      hovered = near;
      $('scroll').classList.toggle('on-sign', !!near);
    }
    if (!pencil) return hidePreview();
    const pos = insertion(e);
    if (pos) preview(pos.grid, pos.start, pos.pitch, beatName(pos.start) + ' · ' + name(pos.pitch, pos.start) + ' · ' + duration(entry));
    else hidePreview();
    return;
  }
  if (drag.id !== e.pointerId) return;
  const dx = e.clientX - drag.x,
    dy = drag.y - e.clientY;
  if (!drag.moved && Math.max(Math.abs(dx), Math.abs(dy)) < 5) return;
  drag.moved = true;
  // The first deliberate movement chooses the axis, so a timing edit never retunes a note.
  drag.axis ||= Math.abs(dx) > Math.abs(dy) ? 'time' : 'pitch';
  const { p, from } = drag.sel;
  if (drag.axis === 'range') {
    // From where it began to here, over the voices between. A whole measure or more snaps to measures.
    const over = +staffAt(e.clientX, e.clientY).dataset.part,
      here = timeAt(e, over),
      [a, b] = [Math.min(drag.first, here), Math.max(drag.first, here) + 1];
    const range = { p: Math.min(p, over), last: Math.max(p, over), from: a, to: Math.min(total(), E.q(b)) };
    const [x, y] = E.barsOf(score, range);
    selection = x !== y ? E.pickBars(score, range.p, range.last, x, y) : range;
    inspect();
    return;
  }
  if (drag.axis === 'length') {
    const over = gridOf(staffAt(e.clientX, e.clientY, p));
    drag.end = Math.max(E.q(from + 0.5), timeAt(e, p, true));
    preview(over, Math.max(over.from, Math.min(drag.end, over.to)), current()?.pitch ?? over.pitchAt(over.center), duration(onPaper(E.q(drag.end - from))));
    return;
  }
  const { lead, grid } = drag;
  if (drag.axis === 'time') {
    // Within its bar a note moves by how far you drag. In another bar it goes where you point.
    const over = gridOf(staffAt(e.clientX, e.clientY, drag.p)),
      times = slots(over, 1, score.parts[drag.p].tuplets);
    drag.start =
      over.bar === grid.bar
        ? shifted([...new Set([...times, lead.start])].sort((a, b) => a - b), grid.x, lead.start, dx)
        : closest(times, over.x, e.clientX);
    drag.alone = e.altKey;
    const first = E.notesIn(score, drag.sel)[0];
    drag.to = E.q(first.start + drag.start - lead.start);
    let why = '';
    try {
      E.movedTo(score, drag.sel, drag.to, drag.alone);
    } catch (no) {
      why = no.message.startsWith('Copy') ? 'Copy and paste instead' : 'Occupied';
    }
    const whole = first === score.parts[drag.sel.p].notes[0] && !drag.alone && score.parts[drag.sel.p].notes.length > 1;
    preview(over, drag.start, lead.pitch, beatName(drag.start) + (why ? ' · ' + why : whole ? ' · whole melody' : ''), !why);
  } else {
    const pitch = Math.max(24, Math.min(96, lead.pitch + Math.round(dy / 9)));
    if (pitch - lead.pitch !== drag.by) sound.ping(pitch, score.parts[drag.p].sound);
    drag.by = pitch - lead.pitch;
    $('pitch').value = name(pitch, lead.start);
    preview(grid, lead.start, pitch, name(pitch, lead.start));
  }
};
function cancelDrag() {
  drag = null;
  hidePreview();
  inspect();
}
$('scroll').onpointerup = (e) => {
  if (drag?.id !== e.pointerId) return;
  const { moved, axis, sel, to, by, alone, end } = drag;
  drag = null;
  hidePreview();
  if (axis === 'range') return inspect();
  selection = sel;
  if (moved && axis === 'time') act(E.movedTo, to, alone);
  else if (moved && axis === 'pitch') act(E.transposed, by);
  else if (moved && axis === 'length') act(E.lasting, onPaper(E.q(end - sel.from)), push);
  inspect();
};
$('scroll').onpointercancel = $('scroll').onlostpointercapture = (e) => {
  if (e.pointerId === drag?.id) cancelDrag();
};
$('scroll').onpointerleave = () => {
  if (!drag) hidePreview();
};
// A double click on a measure picks it in every voice.
$('scroll').ondblclick = (e) => {
  if (pencil || signNear(e)) return;
  const under = barUnder(e);
  if (!under) return;
  selection = E.pickBars(score, 0, score.parts.length - 1, ...E.barsOf(score, under));
  inspect();
};
window.addEventListener('scroll', hidePreview, true);
window.addEventListener('blur', () => {
  if (drag) cancelDrag();
  else hidePreview();
});

let launching = false,
  auditioning = false;
$('withParts').onclick = async () => {
  if (auditioning) {
    stop();
    return;
  }
  if (launching) return;
  try {
    launching = true;
    stop();
    $('listen').pause();
    if (auditioning) stop();
    const item = library.find((x) => x.audio === $('library').value);
    const tmp = { ...score, parts: [...score.parts, { ...item, clips: clipsOf(item) }] };
    full?.hush();
    await sound.play({ score: tmp, mode: 'takes', muted, solo: null, loop });
    auditioning = true;
    $('withParts').textContent = 'Stop preview';
    playIcon(true);
  } catch (e) {
    error(e);
  } finally {
    launching = false;
  }
};
function playIcon(v) {
  if (!v) {
    auditioning = false;
    $('withParts').textContent = 'Hear with other voices';
  }
  running = v;
  $('play').setAttribute('aria-label', v ? 'Stop' : 'Play');
  $('play')
    .querySelector('path')
    .setAttribute('d', v ? 'M4 4H16V16H4Z' : 'M5 2L18 10 5 18Z');
}
function stop() {
  sound.stop();
  playIcon(false);
}
async function start(from) {
  if (launching || busy) return;
  launching = true;
  msg();
  $('listen').pause();
  if (auditioning) stop();
  try {
    // On from where it is; else from what is picked, else from the top.
    const now = running ? sound.position()?.tick : undefined;
    full?.hush();
    await sound.play({ ...options(), from: from ?? now ?? selection?.from ?? 0 });
    playIcon(true);
  } catch (e) {
    stop();
    error(e);
  } finally {
    launching = false;
  }
}
$('play').onclick = () => (running ? stop() : start());
const again = () => running && start();
$('loop').onclick = () => {
  loop = !loop;
  setPress($('loop'), loop);
  again();
  refreshCommands();
};
all('[data-mode]').forEach(
  (b) =>
    (b.onclick = () => {
      mode = b.dataset.mode;
      all('[data-mode]').forEach((x) => setPress(x, x === b));
      $('hint').textContent =
        'Click a note, a rest or a measure; drag or Shift-click for more. Drag a note up or down for pitch, sideways for time. N writes notes, right-click for more.' +
        (mode === 'takes' ? ' Hear edits in Keys.' : '');
      if (running) start();
    }),
);
document.addEventListener('keydown', (e) => {
  if (e.key === 'Escape' && phase) {
    sound.finish(true);
    return;
  }
  if (drag) {
    if (e.key === 'Escape') cancelDrag();
    return;
  }
  if (!score || busy || e.target.closest('dialog,input,select,textarea,[contenteditable]')) return;
  if (staffKey(e)) e.preventDefault();
});
let clipping = null;
// Chosen in the menu of the app or the browser around the page, rather than by a key it gets.
for (const kind of ['copy', 'cut', 'paste'])
  document.addEventListener(kind, (e) => {
    if (!score || busy || e.target.closest?.('dialog,input,select,textarea,[contenteditable]')) return;
    if (!selection || getSelection()?.toString()) return;
    e.preventDefault();
    run(kind);
  });
// A letter is a pitch: on a note its new one, on a rest or with the pencil a new note, and with Shift one more in the chord.
function letterKey(e) {
  if (!selection || e.metaKey || e.ctrlKey || e.altKey || !/^[a-g]$/i.test(e.key)) return false;
  const pitch = E.lettered(score, selection, e.key),
    [n] = E.notesIn(score, selection);
  if (e.shiftKey) return n ? act(E.chorded, pitch) && heard() : true;
  if (n && !pencil) {
    selection = E.pick(selection.p, n);
    const by = pitch - n.pitch;
    if (by) act(E.transposed, by);
    return heard();
  }
  if (write({ p: selection.p, from: selection.from, to: E.q(selection.from + entry) }, pitch)) {
    // The next letter goes after it.
    const { p, to } = selection;
    selection = { p, from: to, to: E.q(to + entry) };
    if (to >= total() - 1e-6) selection = { p, from: E.q(to - entry), to };
    inspect();
  }
  return true;
}
function staffKey(e) {
  if (letterKey(e)) return true;
  const found = byKey.get(keyOf(e)) ?? (e.key.length === 1 ? byKey.get(e.key) : undefined);
  if (!found) return false;
  if (found.on()) found.run();
  return true;
}

// ---- Commands: what the menus, the right-click menu, the search and the keys do

const show = () => document.querySelector('#staff .sel')?.scrollIntoView({ block: 'nearest', inline: 'nearest' });
const ui = {
  // The tie that is picked, else the first one of the picked note.
  tie: () => {
    const n = current();
    return selection?.tie ?? (n && ties().find((t) => t.p === selection.p && t.n === n)?.at);
  },
  act,
  score: () => score,
  sel: () => selection,
  any: () => score.parts.length > 0,
  clipping: () => clipping,
  edit: change,
  set: (values) => {
    const next = { ...copy(score), ...values };
    for (const k of Object.keys(values)) if (values[k] === undefined) delete next[k];
    return save(next);
  },
  undo: () => $('undo').click(),
  redo: () => $('redo').click(),
  canUndo: () => undo.length > 0,
  canRedo: () => redo.length > 0,
  copy: () => {
    clipping = E.copied(score, selection);
    refreshCommands();
    return true;
  },
  pick: (sel) => {
    selection = sel;
    if (sel.bars === undefined) delete sel.bars;
    inspect();
  },
  escape: () => {
    if (pencil) return setPencil(false);
    selection = null;
    verse = 1;
    inspect();
  },
  go: (move, ...args) => {
    selection = move(score, selection, ...args);
    inspect();
    show();
    if (move === E.step) heard();
  },
  goTo: (bar) => {
    const p = selection?.p ?? 0;
    selection = E.pickBars(score, p, p, Math.max(0, Math.min(score.bars - 1, bar)));
    inspect();
    show();
  },
  pencil: () => setPencil(!pencil),
  writing: () => pencil,
  push: () => $('push').click(),
  pushing: () => push,
  last,
  dot,
  length: () => entry,
  nudge: (by) => {
    const length = E.q(lengthNow() + by);
    if (length > 0) act(E.lasting, length, push);
  },
  tune,
  hear: heard,
  lyric: (n) => {
    verse = Math.max(1, Math.min(8, n));
    if (!current()) selection = E.pick(selection.p, E.notesIn(score, selection)[0]);
    inspect();
    $('lyric').select();
  },
  ask,
  say,
  play: () => $('play').click(),
  playStart: () => {
    if (running) stop();
    start(0);
  },
  loop: () => $('loop').click(),
  looping: () => loop,
  loopPicked: () => {
    const [a, b] = E.barsOf(score, selection);
    [$('loopFrom').value, $('loopTo').value] = [a + 1, b + 1];
    if (!loop) $('loop').click();
    start();
  },
  metronome: () => toggle('metronome', !kept.metronome),
  ticking: () => !!kept.metronome,
  repeats: () => toggle('repeats', kept.repeats === false),
  repeating: () => kept.repeats !== false,
  speed: async () => {
    const said = await ask('Practice speed', [
      { name: 'speed', label: 'Speed', options: [50, 60, 70, 80, 90, 100, 110, 125, 150].map((x) => [x, x + '%']), value: speed * 100 },
    ]);
    if (!said) return;
    speed = said.speed / 100;
    $('speed').hidden = speed === 1;
    $('speed').textContent = Math.round(speed * 100) + '%';
    again();
  },
  check: () => (location.href = '/sound-check.html' + location.search),
  midi,
  midiOn: () => !!keysIn,
  keyboard: () => {
    toggle('keyboard', !kept.keyboard);
    paintKeyboard();
  },
  keyboardShown: () => !!kept.keyboard,
  mixer,
  transpose: async () => {
    const said = await ask('Transpose', [
      { name: 'by', label: 'Semitones, down with a minus', type: 'number', value: 2, min: -24, max: 24 },
      { name: 'what', label: 'What', options: [['song', 'The whole song, its keys and chord symbols'], ['picked', 'Only what is picked']], value: selection && E.notesIn(score, selection).length > 1 ? 'picked' : 'song' },
    ]);
    if (!said) return;
    if (said.what === 'picked') act(E.transposed, +said.by);
    else change(E.transposedSong, +said.by);
    if (said.what === 'song' && score.parts.some((p) => p.clips.length)) msg('The notes moved. Your recordings stay as you sang them: hear the new key in Keys.');
  },
  find: async () => {
    const said = await ask('Go to', [{ name: 'where', label: 'A measure’s number, or a section’s name', value: '' }]);
    if (!said) return;
    const named = score.sections.find((x) => x.name.toLowerCase().startsWith(said.where.trim().toLowerCase()));
    const bar = /^\d+$/.test(said.where.trim()) ? +said.where - (score.pickup ? 0 : 1) : named?.bar;
    if (bar === undefined || !said.where.trim()) msg('There is no such place.');
    else ui.goTo(bar);
  },
  zoom: (by) => {
    keep({ zoom: by ? Math.max(0.5, Math.min(3, (kept.zoom || 1) * (by > 0 ? 1.2 : 1 / 1.2))) : 1 });
    const width = parseFloat($('staff').style.getPropertyValue('--staffwidth')) / (+$('staff').style.getPropertyValue('--zoom') || 1);
    $('staff').style.setProperty('--zoom', kept.zoom);
    $('staff').style.setProperty('--staffwidth', width * kept.zoom + 'px');
    requestAnimationFrame(() => {
      lineUp();
      inspect();
    });
  },
  newSong: () => $('newSong').click(),
  songs: () => $('openSongs').click(),
  print: () => window.print(),
  save: download,
  search,
};
function toggle(field, on) {
  keep({ [field]: on });
  refreshCommands();
  again();
}
const list = commands(ui),
  byKey = new Map(list.flatMap((c) => c.keys.map((k) => [k, c])));
const run = (id) => {
  const c = list.find((x) => x.id === id);
  closeMenus();
  if (c.on()) c.run();
};
const item = (c) => {
  const b = el('button', { type: 'button', className: 'item' + (c.rule ? ' rule' : '') });
  b.dataset.command = c.id;
  b.append(el('span', { textContent: c.label }), el('kbd', { textContent: c.keys[0] ? keyName(c.keys[0]) : '' }));
  b.onclick = () => run(c.id);
  return b;
};
function refreshCommands() {
  for (const b of all('.item')) {
    const c = list.find((x) => x.id === b.dataset.command);
    b.disabled = !c.on();
    if (c.pressed) setPress(b, !!c.pressed());
  }
}
for (const menu of [...new Set(list.map((c) => c.menu))].filter(Boolean)) {
  const box = el('details', { name: 'menu', className: 'menu-of' });
  box.append(el('summary', { textContent: menu }), el('div', { className: 'items' }));
  box.lastChild.append(...list.filter((c) => c.menu === menu).map(item));
  box.ontoggle = () => {
    if (!box.open) return;
    refreshCommands();
    // Inside the window, however far right its name is.
    const { left, width } = box.lastChild.getBoundingClientRect();
    box.lastChild.style.marginLeft = Math.min(0, innerWidth - 8 - left - width) + 'px';
  };
  // Another menu opens as the pointer reaches it, once one is open.
  box.onpointerenter = () => {
    if (document.querySelector('#menus details[open]') && !box.open) {
      closeMenus();
      box.open = true;
    }
  };
  $('menus').append(box);
}
const point = el('div', { id: 'point', className: 'items', hidden: true });
point.append(...list.filter((c) => c.point).map(item));
document.body.append(point);
function closeMenus() {
  point.hidden = true;
  for (const m of all('#menus details[open]')) m.open = false;
}
document.addEventListener('pointerdown', (e) => {
  if (!e.target.closest('#menus,#point')) closeMenus();
});
$('scroll').oncontextmenu = (e) => {
  if (busy || !score.parts.length) return;
  e.preventDefault();
  const tie = tieNear(e),
    sign = tie ? null : signNear(e),
    pressed = tie ? { ...E.pick(tie.p, tie.n), tie: tie.at } : sign ? pressedOf(sign)[0] : barUnder(e);
  if (!pressed) return;
  // On what is picked the menu is for all of it.
  const inside =
    selection && pressed.p >= selection.p && pressed.p <= (selection.last ?? selection.p) && pressed.from < selection.to && pressed.to > selection.from;
  if (!inside || tie) selection = pressed;
  inspect();
  point.hidden = false;
  point.style.left = Math.max(4, Math.min(e.clientX, innerWidth - point.offsetWidth - 8)) + 'px';
  point.style.top = Math.max(4, Math.min(e.clientY, innerHeight - point.offsetHeight - 8)) + 'px';
};

// ---- Asking

// A small form; its values, or null when it is closed without an answer.
function ask(title, fields) {
  const form = el('form', { method: 'dialog' });
  form.append(el('h2', { textContent: title }));
  for (const f of fields) {
    const input = f.options ? el('select', { name: f.name }) : el('input', { name: f.name, type: f.type || 'text', placeholder: f.placeholder || '', maxLength: 96 });
    if (f.options) input.append(...f.options.map(([v, label]) => new Option(label, v)));
    if (f.min !== undefined) [input.min, input.max, input.step] = [f.min, f.max, 'any'];
    input.value = String(f.value ?? '');
    const label = el('label', { textContent: f.label });
    label.append(input);
    form.append(label);
  }
  const buttons = el('div', { className: 'answers' });
  buttons.append(el('button', { type: 'button', className: 'flat', textContent: 'Cancel', onclick: () => $('ask').close() }), el('button', { className: 'primary', textContent: 'OK' }));
  form.append(buttons);
  $('ask').replaceChildren(form);
  $('ask').showModal();
  form.querySelector('input,select').select?.();
  return new Promise((done) => {
    form.onsubmit = () => done(Object.fromEntries(new FormData(form)));
    $('ask').onclose = () => done(null);
  });
}
// A chord symbol or a text typed where it goes: Space and Tab go on to the next beat, Return is done.
function say(kind, time) {
  const field = $('say'),
    set = kind === 'chord' ? E.setChord : E.setText,
    get = kind === 'chord' ? E.chordAt : E.textAt;
  const put = () => {
    if (field.value.trim() !== get(score, time)) change(set, time, field.value.trim());
  };
  const open = () => {
    const bar = E.barOf(score, time),
      staff = staffOf(0, bar);
    if (!staff) return (field.hidden = true);
    staff.scrollIntoView({ block: 'nearest', inline: 'nearest' });
    const grid = gridOf(staff),
      [dx, dy] = inSheet();
    field.hidden = false;
    field.style.left = grid.x(time) + dx - 8 + 'px';
    field.style.top = Math.max(0, grid.top - 7 * grid.gap - 18 + dy) + 'px';
    field.placeholder = kind === 'chord' ? 'Cm7' : 'text';
    field.setAttribute('aria-label', (kind === 'chord' ? 'Chord symbol at ' : 'Text at ') + beatName(time));
    field.value = get(score, time);
    field.focus();
    field.select();
  };
  const beat = (by) => {
    const beats = E.starts(score)
      .slice(0, -1)
      .flatMap((s, b) => E.beatsIn(score, b).map((x) => E.q(s + x)));
    return by > 0 ? beats.find((t) => t > time + 1e-6) : beats.findLast((t) => t < time - 1e-6);
  };
  let over = false;
  field.onkeydown = (e) => {
    if (e.key === 'Escape') {
      over = true;
      field.hidden = true;
    } else if (e.key === 'Enter') field.blur();
    else if (e.key === 'Tab' || (e.key === ' ' && kind === 'chord')) {
      put();
      const next = beat(e.shiftKey ? -1 : 1);
      if (next === undefined) field.blur();
      else {
        time = next;
        open();
      }
    } else return;
    e.preventDefault();
  };
  field.onblur = () => {
    if (!over) put();
    over = true;
    field.hidden = true;
  };
  if (!score.parts.length) return msg('Add a voice first.');
  open();
}
// Every command by its name.
function search() {
  const box = $('search'),
    field = box.querySelector('input'),
    found = box.querySelector('.items');
  const paint = () => {
    const words = field.value.toLowerCase().split(/\s+/).filter(Boolean);
    const hits = list.filter((c) => words.every((w) => (c.menu + ' ' + c.label).toLowerCase().includes(w)));
    found.replaceChildren(...hits.map(item));
    for (const b of found.children) b.addEventListener('click', () => box.close(), true);
    refreshCommands();
  };
  field.value = '';
  field.oninput = paint;
  field.onkeydown = (e) => {
    const first = found.querySelector('.item:not(:disabled)');
    if (e.key === 'Enter') first?.click();
    else if (e.key === 'ArrowDown') first?.focus();
    else return;
    e.preventDefault();
  };
  box.onkeydown = (e) => {
    const next = { ArrowDown: 'nextElementSibling', ArrowUp: 'previousElementSibling' }[e.key];
    if (!next || !document.activeElement.matches('.item')) return;
    let to = document.activeElement[next];
    while (to?.disabled) to = to[next];
    (to ?? field).focus();
    e.preventDefault();
  };
  box.onclick = (e) => {
    if (e.target === box) box.close();
  };
  paint();
  box.showModal();
}

// ---- The mixer, the keyboards, files

function mixer() {
  const form = el('form', { method: 'dialog' });
  form.append(el('h2', { textContent: 'Mixer' }));
  score.parts.forEach((part, i) => {
    const row = el('div', { className: 'strip' });
    const set = (values) => edit((s) => Object.assign(s.parts[i], values));
    const pick = el('select', { ariaLabel: 'Sound of ' + part.name });
    pick.append(...SOUND_NAMES.map((n) => new Option(n[0].toUpperCase() + n.slice(1), n)));
    pick.value = part.sound || 'tine';
    pick.onchange = () => {
      set({ sound: pick.value });
      if (!running) sound.ping(part.notes[0]?.pitch ?? 60, pick.value);
    };
    const slider = (field, min, max, value, label) => {
      const input = el('input', { type: 'range', min, max, step: 0.05, value, ariaLabel: label + ' of ' + part.name });
      input.onchange = () => set({ [field]: +input.value });
      input.ondblclick = () => {
        input.value = value === undefined ? 0 : field === 'pan' ? 0 : 1;
        input.onchange();
      };
      const box = el('label', { textContent: label });
      box.append(input);
      return box;
    };
    row.append(el('b', { textContent: part.name }), pick, slider('volume', 0, 2, part.volume ?? 1, 'Volume'), slider('pan', -1, 1, part.pan ?? 0, 'Left or right'));
    form.append(row);
  });
  const buttons = el('div', { className: 'answers' });
  buttons.append(el('button', { className: 'primary', textContent: 'Done' }));
  form.append(buttons);
  $('ask').onclose = null;
  $('ask').replaceChildren(form);
  $('ask').showModal();
}
// A note played on the screen's keyboard or a MIDI one goes where the next note does; with more held, into its chord.
function played(pitch, more) {
  if (!running) sound.ping(pitch, score.parts[selection?.p ?? 0]?.sound);
  if (!score.parts.length || busy) return;
  selection ??= { p: 0, from: 0, to: entry };
  if (more) {
    const before = E.step(score, { p: selection.p, from: selection.from, to: selection.from }, -1);
    const made = E.chorded(score, before, pitch);
    if (made) save(made.score, selection);
    return;
  }
  const at = { p: selection.p, from: selection.from, to: E.q(selection.from + entry) };
  if (!write(at, pitch)) return;
  const { p, to } = selection;
  selection = { p, from: to, to: E.q(to + entry) };
  if (to >= total() - 1e-6) change(E.insertedBars, score.bars, 1);
  selection = { p, from: to, to: E.q(to + entry) };
  inspect();
}
function paintKeyboard() {
  $('keyboard').hidden = !kept.keyboard;
  if (!kept.keyboard || $('keyboard').children.length) return;
  for (let pitch = 36; pitch <= 84; pitch++) {
    const black = [1, 3, 6, 8, 10].includes(pitch % 12);
    const key = el('button', { type: 'button', className: black ? 'black' : 'white', textContent: pitch % 12 ? '' : 'C' + (pitch / 12 - 1) });
    key.setAttribute('aria-label', E.name(pitch));
    key.onpointerdown = (e) => {
      e.preventDefault();
      played(pitch, e.shiftKey);
    };
    $('keyboard').append(key);
  }
}
paintKeyboard();
let keysIn = null;
async function midi() {
  if (keysIn) {
    for (const input of keysIn.inputs.values()) input.onmidimessage = null;
    keysIn = null;
    return refreshCommands();
  }
  if (!navigator.requestMIDIAccess) return msg('This browser has no MIDI. Open Earworms in Chrome to play notes in from a keyboard.');
  try {
    keysIn = await navigator.requestMIDIAccess();
    const down = new Set();
    const listen = () => {
      for (const input of keysIn.inputs.values())
        input.onmidimessage = ({ data: [status, pitch, velocity] }) => {
          if ((status & 0xf0) === 0x90 && velocity) {
            if (pitch >= 24 && pitch <= 96) played(pitch, down.size > 0);
            down.add(pitch);
          } else if ((status & 0xf0) === 0x80 || (status & 0xf0) === 0x90) down.delete(pitch);
        };
    };
    listen();
    keysIn.onstatechange = listen;
    msg(keysIn.inputs.size ? 'Play: each note goes where the last one ended, as long as the length chosen.' : 'No MIDI keyboard found yet. Plug one in and play.');
  } catch {
    keysIn = null;
    msg('The browser didn’t allow MIDI.');
  }
  refreshCommands();
}
async function download(kind, voice) {
  const link = el('a', { download: score.title.replace(/[^\p{L}\p{N} _-]/gu, '').trim() || 'earworm' });
  try {
    if (kind === 'wav') {
      msg('Writing the sound…');
      link.href = URL.createObjectURL(await sound.file({ ...options(), bars: undefined, metronome: false, loop: false }));
      msg();
    } else if (kind === 'png') {
      const svg = await fetch('/api/download/svg?song=' + song).then((r) => r.text());
      link.href = await pictured(svg);
    } else link.href = '/api/download/' + kind + '?song=' + song + (voice === undefined ? '' : '&voice=' + voice);
    link.download += '.' + kind;
    link.click();
  } catch (e) {
    error(e);
  }
}
async function pictured(svg) {
  const pages = new DOMParser().parseFromString('<div>' + svg + '</div>', 'text/html').querySelectorAll('div > svg');
  const images = await Promise.all(
    [...pages].map(async (page) => {
      const { width, height } = page.viewBox.baseVal;
      page.setAttribute('width', width);
      page.setAttribute('height', height);
      const image = new Image();
      image.src = 'data:image/svg+xml;charset=utf-8,' + encodeURIComponent(new XMLSerializer().serializeToString(page));
      await image.decode();
      return image;
    }),
  );
  const canvas = el('canvas', { width: Math.max(...images.map((i) => i.width)), height: images.reduce((sum, i) => sum + i.height, 0) });
  const paper = canvas.getContext('2d');
  paper.fillStyle = 'white';
  paper.fillRect(0, 0, canvas.width, canvas.height);
  let y = 0;
  for (const image of images) {
    paper.drawImage(image, 0, y);
    y += image.height;
  }
  return canvas.toDataURL('image/png');
}
let dots = 0;
function draw() {
  const now = sound.position(),
    pos = now?.pass ?? null;
  if (now === null && running) playIcon(false);
  const at = now?.tick ?? -1,
    progress = now ? Math.max(0, at / total()) : 0;
  // As fine as the shortest note there is.
  const tick = Math.floor(at * 4) / 4;
  if (tick !== lastTick) {
    lastTick = tick;
    all('#staff [data-start]').forEach((g) =>
      g.classList.toggle('lit', at >= 0 && at >= +g.dataset.start - 1e-6 && at < +g.dataset.start + +g.dataset.length - 1e-6),
    );
    const bar = at < 0 ? 0 : E.barOf(score, at),
      beats = score ? E.beatsIn(score, bar) : [0, 4, 8, 12];
    if (dots !== beats.length) {
      dots = beats.length;
      $('beats').replaceChildren(...beats.map(() => el('i')));
    }
    const beat = at < 0 ? -1 : beats.findLastIndex((b) => b <= at - E.starts(score)[bar] + 1e-6);
    all('#beats i').forEach((b, i) => b.classList.toggle('lit', beat === i));
    if (running && at >= 0) document.querySelector('#staff .staff[data-bar="' + bar + '"]')?.scrollIntoView({ block: 'nearest', inline: 'nearest' });
    if (phase === 'record' && pos != null) {
      const lead = pos < 1;
      if (pos >= Number($('cycles').value) + 1) {
        $('recStatus').textContent = 'Finishing…';
        return requestAnimationFrame(draw);
      }
      $('recStatus').textContent = lead
        ? 'Listen first'
        : 'Recording  ·  ' + Math.floor(pos) + ' / ' + $('cycles').value;
      $('count').textContent = beat < 0 ? '·' : beat + 1;
      $('monitor').textContent = lead
        ? 'Come in at the top.'
        : 'Sing your part. Each pass is saved separately.';
      $('finish').disabled = lead;
    }
  }
  document.querySelector('#timeline div').style.width = progress * 100 + '%';
  requestAnimationFrame(draw);
}
function selectTab(value) {
  tab = value;
  all('[data-tab]').forEach((b) => {
    setPress(b, b.dataset.tab === value);
    $(b.dataset.tab).hidden = busy || b.dataset.tab !== value;
  });
  if (value !== 'takes') {
    $('listen').pause();
    if (auditioning) stop();
  }
}
all('[data-tab]').forEach(
  (b) =>
    (b.onclick = () => {
      msg();
      selectTab(b.dataset.tab);
      if (tab === 'takes') fetchLibrary().catch(error);
    }),
);
function setBusy(on) {
  busy = on;
  document.body.classList.toggle('busy', on);
  $('recording').hidden = !on;
  document.querySelector('.tabs').hidden = on;
  for (const v of all('header,.intro,.sheet')) v.inert = on;
  selectTab(tab);
}
function status(title, detail, ready = false) {
  $('recStatus').textContent = title;
  $('count').textContent = '·';
  $('monitor').textContent = detail;
  $('cancel').hidden = $('finish').hidden = !ready;
  $('finish').disabled = false;
}
async function fetchLibrary(preferred) {
  library = await request('takes');
  choices(
    'library',
    library.map((item, i) => [
      item.audio,
      'Take ' +
        (library.length - i) +
        '  ·  Pass ' +
        item.cycle +
        '  ·  ' +
        item.notes.length +
        ' notes',
    ]),
    preferred || $('library').value,
  );
  showTake();
}
// Takes count their length in whole notes.
const tooLong = (item) => item.bars * 16 > total() + 1e-6;
function showTake() {
  if (auditioning) stop();
  const item = library.find((x) => x.audio === $('library').value);
  $('review').hidden = !item;
  $('empty').hidden = !!item;
  $('library').disabled = !item;
  if (!item) return;
  $('listen').src = '/api/audio/' + item.audio;
  const notes = item.notes.map((x) => name(x.pitch)).join(' ');
  $('detected').textContent =
    (notes || 'No clear pitches. Add the take and edit its rests to enter notes.') +
    (item.trimmed ? ' Only the length of the song was imported.' : '') +
    (item.bpm !== score.bpm ? ' Change the score tempo back to ' + item.bpm + ' to add this take.' : '') +
    (tooLong(item) ? ' Make the song longer to add this take.' : '');
  $('transcript').value =
    item.transcript ||
    item.notes
      .map((x) => x.word)
      .join(' ')
      .trim();
  $('withParts').disabled = $('keep').disabled = item.bpm !== score.bpm || tooLong(item);
}
$('library').onchange = showTake;
// A take holds as many bars as the song had when it was sung.
const clipsOf = (item) => [{ audio: item.audio, at: 0, start: 0, bars: item.bars }];
async function addPart(line, clips = []) {
  const p = score.parts.length;
  if (p >= 12) throw Error('This version supports up to twelve voices.');
  const ok = await edit(
    (s) => s.parts.push({ notes: line, clips, name: 'Voice ' + (p + 1) }),
    line.length ? E.pick(p, line[0]) : null,
  );
  if (ok) {
    selectTab('rec');
    if (line.length) {
      $('line').value = '';
      $('words').value = '';
    }
    const staff = document.querySelector('#staff .staff[data-part="' + p + '"]');
    const box = staff.getBoundingClientRect();
    if (box.bottom > innerHeight - 24 || box.top < 24)
      staff.scrollIntoView({ block: 'center', inline: 'nearest' });
  }
}
$('keep').onclick = async () => {
  try {
    $('listen').pause();
    if (auditioning) stop();
    const item = library.find((x) => x.audio === $('library').value);
    const notes = copy(item.notes);
    if (
      notes.length &&
      $('transcript').value.trim() !==
        (item.transcript ||
          notes
            .map((n) => n.word)
            .join(' ')
            .trim())
    )
      applyWords(notes, $('transcript').value);
    if (
      notes.length &&
      item.transcript &&
      item.transcript.split(/\s+/).length > notes.length &&
      $('transcript').value === item.transcript
    )
      throw Error('More words than notes. Shorten the text or clear it and edit the score.');
    await addPart(notes, clipsOf(item));
  } catch (e) {
    error(e);
  }
};
$('blank').onclick = () => addPart([]).catch(error);
$('writeAdd').onclick = async () => {
  try {
    const notes = parseLine($('line').value, score.parts, +$('template').value, $('words').value, total());
    await addPart(notes);
  } catch (e) {
    error(e);
  }
};
async function capture(action, file) {
  if (busy || sending || launching) return;
  msg();
  stop();
  setBusy(true);
  $('listen').pause();
  const dictate = action === 'dictate',
    bars = action === 'record' ? +$('cycles').value : 1;
  try {
    if (!file) {
      status('Waiting for microphone…', 'Allow microphone access to continue.');
      // A part is sung over the whole song, once through and at its own speed.
      const over = { ...options(), bars: undefined, order: undefined, speed: 1, metronome: kept.metronome || !score.parts.length };
      full?.hush();
      file = await sound.record(over, bars, dictate, () => {
        phase = action;
        lastTick = -1;
        status(
          dictate ? 'Dictating' : 'Listen first',
          dictate ? 'Say note names and octaves. Stop when done.' : 'Come in on the next downbeat.',
          true,
        );
      });
    }
    if (!file) return;
    phase = '';
    status(dictate ? 'Decoding words…' : 'Reading your take…', 'Processing on this Mac.');
    const ref = $('rhythm').value;
    const result = await request(
      'capture?action=' +
        action +
        '&bars=' +
        bars +
        '&mode=' +
        (ref === 'free' ? 'free' : 'match') +
        '&index=' +
        (ref === 'free' ? 0 : ref),
      'POST',
      file,
    );
    if (dictate) {
      $('line').value = result.text;
      if (!result.text) msg('Nothing recognized. Try again or type the line.');
    } else {
      await fetchLibrary(result[0].audio);
      selectTab('takes');
    }
  } catch (e) {
    error(e);
  } finally {
    phase = '';
    setBusy(false);
  }
}
$('record').onclick = () => capture('record');
$('dictate').onclick = () => capture('dictate');
$('cancel').onclick = () => sound.finish(true);
$('finish').onclick = () => sound.finish();
$('file').onchange = (e) => {
  if (e.target.files[0]) capture('import', e.target.files[0]);
  e.target.value = '';
};
$('listen').onplay = () => stop();
// Edits made elsewhere (by Pi, in another window) show within a second, and join what Undo takes back.
async function refresh() {
  if (busy || sending || drag || !score || document.hidden || $('songs').open) return;
  if (document.activeElement.matches('input,textarea,[contenteditable]')) return;
  const rev = await request('revision');
  if (busy || sending || drag || rev === revision) return;
  const data = await request('score');
  if (busy || sending || drag || data.revision === revision) return;
  const prior = score;
  remember(prior);
  redo.length = 0;
  if (prior.parts.length !== data.score.parts.length) {
    solo = selection = null;
    muted.clear();
  }
  paint(data);
  if (running) await start();
}
let away = false;
async function follow() {
  try {
    await refresh();
    if (away) $('saved').textContent = 'Saved locally';
    away = false;
  } catch {
    away = true;
    $('saved').textContent = 'Earworms isn’t running';
  }
  setTimeout(follow, 1000);
}
setTimeout(follow, 1000);
window.addEventListener('pagehide', () => {
  sound.finish(true);
  stop();
});
$('song').onchange = () => goTo($('song').value);
$('meter').onclick = () => run('meter');
$('key').onclick = () => run('key');
$('speed').onclick = () => run('speed');
$('newSong').onclick = async () => {
  try {
    goTo((await request('songs', 'POST', '{}')).song);
  } catch (e) {
    error(e);
  }
};
for (const id of ['loopFrom', 'loopTo'])
  $(id).onchange = () => {
    again();
  };

// The rhythm of a draft is as right as its tempo: tap it, and the recording is heard again at that.
let taps = [];
$('tap').onclick = (e) => {
  const now = e.timeStamp;
  if (now - taps.at(-1) > 2500) taps = [];
  taps.push(now);
  taps = taps.slice(-9);
  const bpm = taps.length > 1 ? Math.round((60000 * (taps.length - 1)) / (now - taps[0])) : 0;
  const good = taps.length >= 4 && bpm >= 45 && bpm <= 200;
  $('tap').textContent = bpm ? bpm + ': keep tapping' : 'Keep tapping';
  $('redraft').hidden = !good;
  $('redraft').textContent = 'Draft it again at ' + bpm;
  $('redraft').dataset.bpm = bpm;
};
const listenAgain = async (bpm) => {
  if (busy || sending) return;
  stop();
  msg();
  $('redraft').disabled = $('afresh').disabled = true;
  $('saved').textContent = 'Listening again…';
  try {
    const prior = score;
    const data = await request(
      'songs/' + song + '/redraft',
      'POST',
      JSON.stringify({ revision, bpm }),
    );
    remember(prior);
    redo.length = 0;
    selection = null;
    paint(data);
    taps = [];
    $('redraft').hidden = true;
    $('tap').textContent = 'Tap the tempo';
  } catch (e) {
    $('saved').textContent = 'Saved locally';
    error(e);
  } finally {
    $('redraft').disabled = $('afresh').disabled = false;
  }
};
$('redraft').onclick = () => listenAgain(+$('redraft').dataset.bpm);
$('afresh').onclick = () => listenAgain();
$('keepVersion').onclick = async () => {
  try {
    const home = await fetch('/api/score?song=' + about.version_of).then((r) => r.json());
    const res = await fetch('/api/score?song=' + about.version_of, {
      method: 'PUT',
      headers: { 'X-Earworms': 'local', 'Content-Type': 'application/json' },
      body: JSON.stringify({ revision: home.revision, score: { ...score, title: home.score.title } }),
    });
    if (!res.ok) throw Error('The first song could not be changed. Try again.');
    goTo(about.version_of);
  } catch (e) {
    error(e);
  }
};
// Pi shows a way out until it hears that this page is here.
if (inPi) window.parent.postMessage({ earworms: 'ready' }, '*');
// Its answers come after the page is set up: the first song may be waiting.
songsPanel({ request, goTo, askPi: inPi ? askPi : null, song, pause: stop });
full = fullPanel({
  request,
  goTo,
  askPi: inPi ? askPi : null,
  song,
  title: () => score?.title ?? '',
  pause: stop,
  error,
});
request('songs')
  .then((songs) =>
    choices(
      'song',
      songs.filter((s) => !s.shelved || s.song === song).map((s) => [s.song, s.title]),
      song,
    ),
  )
  .catch(error);
request('score')
  .then((data) => {
    const [first] = data.score.parts[0]?.notes ?? [];
    selection = first ? E.pick(0, first) : null;
    paint(data);
    if (score.parts[0]?.notes.length) $('rhythm').value = '0';
    selectTab('rec');
    document.querySelector('[data-mode="takes"]').click();
    draw();
  })
  .catch(error);
