import { geometry, nearest, place, shifted } from './placement.js';
import * as notes from './edit.js';
import * as sound from './audio.js';
import { songsPanel } from './songs.js';
import { parseLine, name, applyWords } from './line.js';
const $ = (id) => document.getElementById(id),
  all = (s) => [...document.querySelectorAll(s)];
const copy = (x) => structuredClone(x);
const el = (tag, props = {}) => Object.assign(document.createElement(tag), props);
const colors = ['#108472', '#d96839', '#5067a1', '#975d94', '#a0881d'];
const query = new URLSearchParams(location.search);
const song = query.get('song') || 'main';
// Shown inside Pi: `app` for its Earworms app, `session` beside a conversation about this song.
const inPi = query.get('in');
const askPi = (earworms, id) => window.parent.postMessage({ earworms, song: id }, '*');
function goTo(id) {
  // A session is about one song: another one has a session of its own.
  if (inPi === 'session' && id !== song) askPi('work', id);
  else location.search = '?song=' + id + (inPi ? '&in=' + inPi : '');
}
// "1 &" in a one-bar loop, "3 · 1 &" in the third bar of a longer song.
const beatName = (t) => {
  const beat = 1 + Math.floor((t % 16) / 4) + ['', ' e', ' &', ' a'][t % 4];
  return score.bars > 1 ? 1 + Math.floor(t / 16) + ' · ' + beat : beat;
};
const total = () => 16 * score.bars;
const undo = [],
  redo = [];
let score,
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
// Only some bars, counted from 1 and both included; the whole song while they are blank.
function heardBars() {
  const [from, to] = [+$('loopFrom').value || 1, +$('loopTo').value || score.bars];
  return from > 1 || to < score.bars ? { from: from - 1, to: Math.max(from, to), of: score.bars } : null;
}
const options = () => ({ mix: [score, mode, muted, solo], loop, bars: heardBars() });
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
  $('staff').innerHTML = data.svg;
  if (!score.parts.length)
    $('staff').textContent = 'Record a part or choose Write to add a blank staff.';
  $('title').textContent = score.title;
  document.title = score.title + ' · Earworms';
  $('meta').textContent =
    (score.bars === 1 ? 'One bar' : score.bars + ' bars') + '  /  ' + score.parts.length + (score.parts.length === 1 ? ' voice' : ' voices');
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
  $('staff').style.setProperty(
    '--staffwidth',
    Math.max(268, Math.round(
        width * (score.bars > 1 ? 0.28 : matchMedia('(max-width:600px)').matches ? 0.43 : 0.52),
      )) + 'px',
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
  fn(next, selection ? notes.notesIn(next, selection)[0] : null);
  return save(next, sel);
}
// A command of edit.js on what is picked. Answers whether it changed anything.
function act(command, ...args) {
  if (!selection || busy) return false;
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
$('undo').onclick = () => undo.length && save(undo.at(-1), null, 'undo');
$('redo').onclick = () => redo.length && save(redo.at(-1), null, 'redo');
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
  // Never cut music off by typing a number.
  const used = Math.max(
    1,
    ...score.parts.flatMap((p) => [
      ...p.notes.map((n) => Math.ceil((n.start + n.length) / 16)),
      ...p.clips.map((c) => c.at + c.bars),
    ]),
  );
  if (bars < used) {
    $('bars').value = score.bars;
    msg('There is music up to bar ' + used + '. Delete it first to make the song shorter.');
  } else edit((s) => {
    s.bars = bars;
    s.sections = s.sections.filter((x) => x.bar < bars);
  });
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
  const found = selection ? notes.notesIn(score, selection) : [];
  return found.length === 1 ? found[0] : null;
};
let push = false;
const undot = (length) => ([3, 6, 12, 24].includes(length) ? length / 1.5 : length);
function inspect() {
  if (selection && (!score.parts[selection.p] || selection.from >= total())) selection = null;
  const n = current(),
    found = selection ? notes.notesIn(score, selection) : [],
    rest = selection && !found.length;
  all('.sel').forEach((e) => e.classList.remove('sel'));
  if (selection)
    all('#staff .note[data-part="' + selection.p + '"], #staff .rest[data-part="' + selection.p + '"]').forEach(
      (e) =>
        e.classList.toggle('sel', +e.dataset.start >= selection.from && +e.dataset.start < selection.to),
    );
  $('selection').textContent = selection
    ? score.parts[selection.p].name +
      '  /  ' +
      notes.pickedName(score, selection) +
      '  /  ' +
      beatName(found[0]?.start ?? selection.from)
    : 'Select a note or a rest to edit';
  for (const id of ['up', 'down', 'remove']) $(id).disabled = !found.length;
  $('lyric').disabled = $('start').disabled = !n;
  $('length').disabled = !n && !rest;
  $('lyric').value = n?.word || '';
  $('pitch').value = n ? name(n.pitch) : '–';
  const part = selection ? score.parts[selection.p].notes : [],
    i = n ? part.indexOf(n) : -1;
  choices(
    'start',
    n
      ? Array.from({ length: total() }, (_, j) => [j, beatName(j)]).filter(
          ([j]) => i === 0 || place(part, i, j, n.length, total()),
        )
      : [['', '–']],
    n?.start,
  );
  const length = n ? n.length : rest ? selection.to - selection.from : 0;
  choices(
    'length',
    length
      ? [...new Set([1, 2, 3, 4, 6, 8, 12, 16, 24, length])]
          .sort((a, b) => a - b)
          .map((j) => [j, duration(j)])
      : [['', '–']],
    length,
  );
  const shown = selection
    ? length || (found.every((x) => x.length === found[0].length) ? found[0].length : 0)
    : +$('entry').value;
  all('[data-length-key]').forEach((b) => setPress(b, undot(shown) === +b.dataset.lengthKey));
  setPress($('dot'), undot(shown) !== shown);
  $('dot').disabled = !selection || !notes.dotted(shown);
  $('undo').disabled = !undo.length;
  $('redo').disabled = !redo.length;
  placeHandle();
}
function heard(sel = selection) {
  const [n] = sel ? notes.notesIn(score, sel) : [];
  if (n && !running) sound.unlock().then(() => sound.ping(n.pitch));
}
function tune(delta) {
  if (act(notes.transposed, delta)) heard();
}
// A new length for what is picked, and for the next note written.
function last(length) {
  if ([1, 2, 4, 8].includes(length)) $('entry').value = length;
  if (selection) act(notes.lasting, length, push);
  else inspect();
}
$('up').onclick = () => tune(1);
$('down').onclick = () => tune(-1);
all('[data-length-key]').forEach((b) => (b.onclick = () => last(+b.dataset.lengthKey)));
const lengthNow = () => current()?.length ?? (selection ? selection.to - selection.from : 0);
const dot = () => last(notes.dotted(lengthNow()) || lengthNow());
$('dot').onclick = dot;
$('push').onclick = () => {
  push = !push;
  setPress($('push'), push);
};
// The keys stay with the staff when a button of the inspector is pressed.
$('inspector').onmousedown = (e) => {
  if (e.target.closest('button')) e.preventDefault();
};
const sing = (on) => {
  const word = $('lyric').value.trim();
  act(notes.worded, word);
  if (on) {
    selection = notes.step(score, selection, 1);
    inspect();
    $('lyric').select();
  }
};
$('lyric').onchange = () => sing(false);
// As in notation programs: Space goes on to the next note, a hyphen says the word does too.
$('lyric').onkeydown = (e) => {
  if (e.key === 'Enter') e.target.blur();
  else if (e.key === ' ' || (e.key === '-' && e.target.value.trim())) {
    e.preventDefault();
    if (e.key === '-') e.target.value = e.target.value.trim() + '-';
    sing(true);
  }
};
$('length').onchange = () => last(+$('length').value);
$('start').onchange = () => act(notes.movedTo, +$('start').value);
$('remove').onclick = () => act(notes.erased);

function duration(length) {
  const said = notes.lengthName(length);
  return said[0].toUpperCase() + said.slice(1);
}

// The handle at the end of the one note or rest that is picked, dragged for its length.
const handle = el('div', { id: 'handle', hidden: true, title: 'Drag for its length' });
$('scroll').append(handle);
const barOf = (p, tick) =>
  document.querySelector('#staff .staff[data-part="' + p + '"][data-bar="' + Math.floor(tick / 16) + '"]');
function placeHandle() {
  const one = selection && notes.notesIn(score, selection).length < 2;
  const ends = one && barOf(selection.p, selection.to - 1),
    starts = one && barOf(selection.p, selection.from);
  handle.hidden = !ends || !starts;
  if (handle.hidden) return;
  const [a, b] = [geometry(starts), geometry(ends)];
  const box = $('scroll').getBoundingClientRect(),
    x = b.ticks[selection.to - b.from];
  // On a line of its own when what it ends began on the line before.
  const from = a.top === b.top ? a.ticks[selection.from - a.from] : b.ticks[0];
  handle.style.left = x - box.left + $('scroll').scrollLeft + 'px';
  handle.style.top = b.top - 2.4 * b.gap - box.top + $('scroll').scrollTop + 'px';
  handle.style.setProperty('--reach', Math.max(0, x - from) + 'px');
}

const bubble = el('div', { id: 'bubble', hidden: true });
const marker = el('div', { id: 'marker', hidden: true });
document.body.append(bubble, marker);
function hidePreview() {
  bubble.hidden = marker.hidden = true;
}
function preview(grid, start, pitch, text, ok = true) {
  const x = grid.ticks[start - grid.from],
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
  if (e.target.closest('.note,.rest,.clef,.meterSig,.barLine,.tie,#handle')) return;
  const staves = all('#staff .staff');
  if (!staves.length) return;
  const staff = staffAt(e.clientX, e.clientY);
  const p = +staff.dataset.part,
    grid = geometry(staff);
  if (
    Math.abs(e.clientY - grid.center) > 4.5 * grid.gap ||
    e.clientX < grid.ticks[0] - grid.gap ||
    e.clientX > grid.ticks[16] + grid.gap
  )
    return;
  const start = grid.from + nearest(grid.ticks, e.clientX);
  const target = place(score.parts[p].notes, -1, start, +$('entry').value, total());
  return { p, grid, start, pitch: grid.pitchAt(e.clientY), target };
}

// The staff nearest a point: of one voice only, for a note being dragged in time.
function staffAt(x, y, part) {
  const away = (s) => {
    const r = s.querySelectorAll(':scope > path')[2].getBoundingClientRect();
    return Math.abs(r.top - y) + 4 * Math.max(0, r.left - x, x - r.right);
  };
  const staves = all('#staff .staff' + (part === undefined ? '' : '[data-part="' + part + '"]'));
  return staves.reduce((best, s) => (away(s) < away(best) ? s : best));
}

function addNote({ p, start, pitch, target }) {
  if (!target) {
    msg('That spot is taken. Click a rest or empty time in this voice.');
    return;
  }
  sound.unlock().then(() => sound.ping(pitch));
  edit((s) => s.parts[p].notes.splice(target.at, 0, { pitch, start, length: target.length, word: '' }), {
    p,
    from: start,
    to: start + target.length,
  });
}

$('scroll').onpointerdown = (e) => {
  if (e.button !== 0 || !e.isPrimary || busy || drag) return;
  const staff = e.target.closest('.staff');
  if (e.target.closest('.clef')) {
    const picker = all('.clef-select')[+staff.dataset.part];
    picker.focus();
    picker.showPicker?.();
    return;
  }
  const byHandle = e.target === handle,
    sign = e.target.closest('.note,.rest');
  const insert = byHandle || sign ? null : insertion(e);
  if (!byHandle && !sign && !insert) return;
  e.preventDefault();
  document.activeElement.blur();
  hidePreview();
  msg();
  const origin = { x: e.clientX, y: e.clientY, id: e.pointerId };
  if (byHandle) {
    drag = { ...origin, sel: selection, axis: 'length', end: selection.to };
  } else if (sign) {
    const p = +sign.dataset.part,
      n = score.parts[p]?.notes[+sign.dataset.index];
    const start = +sign.dataset.start;
    const pressed = n ? notes.pick(p, n) : { p, from: start, to: start + +sign.dataset.length };
    if (e.shiftKey && selection?.p === p) {
      selection = {
        p,
        from: Math.min(selection.from, pressed.from),
        to: Math.max(selection.to, pressed.to),
      };
      inspect();
      return;
    }
    // A press on one of several picked notes takes hold of them all.
    const several =
      selection?.p === p &&
      pressed.from >= selection.from &&
      pressed.to <= selection.to &&
      notes.notesIn(score, selection).length > 1;
    if (!several) selection = pressed;
    inspect();
    if (!n) return;
    heard(pressed);
    const lead = notes.notesIn(score, selection)[0];
    // A note tied over a barline moves by its first notehead's bar.
    drag = { ...origin, sel: selection, grid: geometry(barOf(p, lead.start)), lead, by: 0, start: lead.start };
  } else {
    drag = { ...origin, insert };
  }
  $('scroll').setPointerCapture(e.pointerId);
};

$('scroll').onpointermove = (e) => {
  if (!drag) {
    if (busy || e.pointerType === 'touch') return hidePreview();
    const pos = insertion(e);
    if (pos?.target)
      preview(
        pos.grid,
        pos.start,
        pos.pitch,
        beatName(pos.start) + ' · ' + name(pos.pitch) + ' · ' + duration(pos.target.length),
      );
    else hidePreview();
    return;
  }
  if (drag.id !== e.pointerId) return;
  const dx = e.clientX - drag.x,
    dy = drag.y - e.clientY;
  if (!drag.moved && Math.max(Math.abs(dx), Math.abs(dy)) < 5) return;
  drag.moved = true;
  if (drag.insert) return cancelDrag();
  // The first deliberate movement chooses the axis, so a timing edit never retunes a note.
  drag.axis ||= Math.abs(dx) > Math.abs(dy) ? 'time' : 'pitch';
  const { p, from } = drag.sel;
  if (drag.axis === 'length') {
    const over = geometry(staffAt(e.clientX, e.clientY, p));
    let tick = 1;
    for (let i = 2; i <= 16; i++)
      if (Math.abs(over.ticks[i] - e.clientX) < Math.abs(over.ticks[tick] - e.clientX)) tick = i;
    drag.end = Math.max(from + 1, over.from + tick);
    const at = Math.max(over.from, Math.min(drag.end, over.from + 16));
    preview(over, at, current()?.pitch ?? over.pitchAt(over.center), duration(drag.end - from));
    return;
  }
  const { lead, grid } = drag;
  if (drag.axis === 'time') {
    // Within its bar a note moves by how far you drag. In another bar it goes where you point.
    const over = geometry(staffAt(e.clientX, e.clientY, p));
    drag.start =
      over.from === grid.from
        ? grid.from + shifted(grid.ticks, lead.start - grid.from, dx)
        : over.from + nearest(over.ticks, e.clientX);
    drag.alone = e.altKey;
    let ok = true;
    try {
      notes.movedTo(score, drag.sel, drag.start, drag.alone);
    } catch {
      ok = false;
    }
    const whole = lead === score.parts[p].notes[0] && !drag.alone && score.parts[p].notes.length > 1;
    preview(
      over,
      drag.start,
      lead.pitch,
      beatName(drag.start) + (ok ? (whole ? ' · whole melody' : '') : ' · Occupied'),
      ok,
    );
  } else {
    const pitch = Math.max(24, Math.min(96, lead.pitch + Math.round(dy / 9)));
    if (pitch - lead.pitch !== drag.by) sound.ping(pitch);
    drag.by = pitch - lead.pitch;
    $('pitch').value = name(pitch);
    preview(grid, lead.start, pitch, name(pitch));
  }
};
function cancelDrag() {
  drag = null;
  hidePreview();
  inspect();
}
$('scroll').onpointerup = (e) => {
  if (drag?.id !== e.pointerId) return;
  const { insert, moved, axis, sel, start, by, alone, end } = drag;
  drag = null;
  hidePreview();
  if (insert) return addNote(insert);
  selection = sel;
  if (moved && axis === 'time') act(notes.movedTo, start, alone);
  else if (moved && axis === 'pitch') act(notes.transposed, by);
  else if (moved && axis === 'length') act(notes.lasting, end - sel.from, push);
  inspect();
};
$('scroll').onpointercancel = $('scroll').onlostpointercapture = (e) => {
  if (e.pointerId === drag?.id) cancelDrag();
};
$('scroll').onpointerleave = () => {
  if (!drag) hidePreview();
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
    await sound.play({ mix: [tmp, 'takes', muted, null], loop });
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
async function start() {
  if (launching || busy) return;
  launching = true;
  msg();
  $('listen').pause();
  if (auditioning) stop();
  try {
    await sound.play(options());
    playIcon(true);
  } catch (e) {
    stop();
    error(e);
  } finally {
    launching = false;
  }
}
$('play').onclick = () => (running ? stop() : start());
$('loop').onclick = () => {
  loop = !loop;
  setPress($('loop'), loop);
  if (running) start();
};
all('[data-mode]').forEach(
  (b) =>
    (b.onclick = () => {
      mode = b.dataset.mode;
      all('[data-mode]').forEach((x) => setPress(x, x === b));
      $('hint').textContent =
        'Click a note or rest to change it, open staff to add one. Drag up or down for pitch, sideways for time; the first note moves the whole melody (hold Option for it alone).' +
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
const LENGTHS = { 3: 1, 4: 2, 5: 4, 6: 8, 7: 16 };
let clipping = [];
// The keys of notation programs. Answers whether the key was one.
function staffKey(e) {
  const command = e.metaKey || e.ctrlKey,
    key = e.key.length === 1 ? e.key.toLowerCase() : e.key;
  if (command && key === 'z') {
    $(e.shiftKey ? 'redo' : 'undo').click();
    return true;
  }
  if (e.code === 'Space') {
    $('play').click();
    return true;
  }
  if (command && key === 'a' && score.parts.length) {
    selection = { p: selection?.p ?? 0, from: 0, to: total() };
    inspect();
    return true;
  }
  if (!selection) return false;
  const found = notes.notesIn(score, selection);
  if (command) {
    if ((key === 'c' || key === 'x') && found.length) {
      clipping = notes.copied(score, selection);
      if (key === 'x') act(notes.erased);
    } else if (key === 'v') act(notes.written, clipping);
    else if (key === 'l' && current()) $('lyric').select();
    else return false;
    return true;
  }
  if (key === 'ArrowUp' || key === 'ArrowDown') tune((key === 'ArrowUp' ? 1 : -1) * (e.shiftKey ? 12 : 1));
  else if (key === 'ArrowLeft' || key === 'ArrowRight') {
    const by = key === 'ArrowRight' ? 1 : -1;
    // With Option in time; with Option and Shift the first note alone.
    if (e.altKey) {
      if (found.length) act(notes.movedTo, found[0].start + by, e.shiftKey);
    } else {
      selection = (e.shiftKey ? notes.stretch : notes.step)(score, selection, by);
      inspect();
      document.querySelector('#staff .sel')?.scrollIntoView({ block: 'nearest', inline: 'nearest' });
      if (!e.shiftKey) heard();
    }
  } else if (e.altKey) return false;
  else if (LENGTHS[key]) last(LENGTHS[key]);
  else if (key === '.') dot();
  else if (key === '[' || key === ']') {
    const length = lengthNow() + (key === ']' ? 1 : -1);
    if (length > 0) act(notes.lasting, length, push);
  } else if (['Delete', 'Backspace', '0'].includes(key)) act(notes.erased);
  else if (key === 'Escape') {
    selection = null;
    inspect();
  } else {
    const pitch = key.length === 1 ? notes.lettered(score, selection, key) : null;
    if (pitch === null) return false;
    if (found.length) {
      selection = notes.pick(selection.p, found[0]);
      act(notes.transposed, pitch - found[0].pitch);
      heard();
    } else if (act(notes.written, [{ pitch, start: 0, length: +$('entry').value, word: '' }])) {
      heard();
      // The next letter goes after it.
      selection = { p: selection.p, from: selection.to, to: 2 * selection.to - selection.from };
      inspect();
    }
  }
  return true;
}
function draw() {
  const pos = sound.position();
  if (pos === null && running) playIcon(false);
  const progress = pos == null ? 0 : Math.max(0, pos % 1);
  const tick = pos == null ? -1 : Math.floor(progress * total());
  if (tick !== lastTick) {
    lastTick = tick;
    all('#staff [data-part]').forEach((g) =>
      g.classList.toggle('lit', tick >= +g.dataset.start && tick < +g.dataset.start + +g.dataset.length),
    );
    all('#beats i').forEach((b, i) => b.classList.toggle('lit', Math.floor((tick % 16) / 4) === i));
    if (phase === 'record' && pos != null) {
      const lead = pos < 1;
      if (pos >= Number($('cycles').value) + 1) {
        $('recStatus').textContent = 'Finishing…';
        return requestAnimationFrame(draw);
      }
      $('recStatus').textContent = lead
        ? 'Listen first'
        : 'Recording  ·  ' + Math.floor(pos) + ' / ' + $('cycles').value;
      $('count').textContent = tick < 0 ? '·' : 1 + Math.floor((tick % 16) / 4);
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
    (item.bars > score.bars ? ' Make the song ' + item.bars + ' bars long to add this take.' : '');
  $('transcript').value =
    item.transcript ||
    item.notes
      .map((x) => x.word)
      .join(' ')
      .trim();
  $('withParts').disabled = $('keep').disabled = item.bpm !== score.bpm || item.bars > score.bars;
}
$('library').onchange = showTake;
// A take holds as many bars as the song had when it was sung.
const clipsOf = (item) => [{ audio: item.audio, at: 0, start: 0, bars: item.bars }];
async function addPart(line, clips = []) {
  const p = score.parts.length;
  if (p >= 12) throw Error('This version supports up to twelve voices.');
  const ok = await edit(
    (s) => s.parts.push({ notes: line, clips, name: 'Voice ' + (p + 1) }),
    line.length ? notes.pick(p, line[0]) : null,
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
      file = await sound.record(options(), bars, dictate, () => {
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
document.onclick = (e) => {
  if (!e.target.closest('#export') || e.target.closest('.menu')) $('export').open = false;
};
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
for (const a of all('#export a')) a.href += '?song=' + song;
$('song').onchange = () => goTo($('song').value);
$('newSong').onclick = async () => {
  try {
    goTo((await request('songs', 'POST', '{}')).song);
  } catch (e) {
    error(e);
  }
};
for (const id of ['loopFrom', 'loopTo'])
  $(id).onchange = () => {
    if (running) start();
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
$('redraft').onclick = async () => {
  if (busy || sending) return;
  stop();
  msg();
  $('redraft').disabled = true;
  $('saved').textContent = 'Listening again…';
  try {
    const prior = score;
    const data = await request(
      'songs/' + song + '/redraft',
      'POST',
      JSON.stringify({ revision, bpm: +$('redraft').dataset.bpm }),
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
    $('redraft').disabled = false;
  }
};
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
songsPanel({ request, goTo, askPi: inPi ? askPi : null, song, pause: stop });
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
    selection = first ? notes.pick(0, first) : null;
    paint(data);
    if (score.parts[0]?.notes.length) $('rhythm').value = '0';
    selectTab('rec');
    document.querySelector('[data-mode="takes"]').click();
    draw();
  })
  .catch(error);
