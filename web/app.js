import { geometry, nearest, place, shifted, shiftVoice } from './placement.js';
import * as sound from './audio.js';
import { parseLine, name, applyWords } from './line.js';
const $ = (id) => document.getElementById(id),
  all = (s) => [...document.querySelectorAll(s)];
const copy = (x) => structuredClone(x);
const el = (tag, props = {}) => Object.assign(document.createElement(tag), props);
const colors = ['#108472', '#d96839', '#5067a1', '#975d94', '#a0881d'];
const song = new URLSearchParams(location.search).get('song') || 'main';
// "1 &" in a one-bar loop, "3 · 1 &" in the third bar of a longer song.
const beatName = (t) => {
  const beat = 1 + Math.floor((t % 16) / 4) + ['', ' e', ' &', ' a'][t % 4];
  return score.bars > 1 ? 1 + Math.floor(t / 16) + ' · ' + beat : beat;
};
const total = () => 16 * score.bars;
const undo = [],
  redo = [];
let score,
  revision,
  selection,
  mode = 'takes',
  loop = true,
  solo = null,
  muted = new Set();
let running = false,
  busy = false,
  writing = false,
  drag = null,
  phase = '',
  tab = 'rec',
  library = [],
  lastTick = -1;
const options = () => ({ mix: [score, mode, muted, solo], loop });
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
  $('staff').innerHTML = data.svg;
  if (!score.parts.length)
    $('staff').textContent = 'Record a part or choose Write to add a blank staff.';
  $('title').textContent = score.title;
  document.title = score.title + ' · Earworms';
  $('meta').textContent =
    (score.bars === 1 ? 'One bar' : score.bars + ' bars') + '  /  ' + score.parts.length + (score.parts.length === 1 ? ' voice' : ' voices');
  $('bpm').value = score.bpm;
  $('bars').value = score.bars;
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
  requestAnimationFrame(lineUp);
  lastTick = -1;
}
async function save(next, sel = selection, history = 'push') {
  if (writing || busy) return false;
  writing = true;
  msg();
  $('saved').textContent = 'Saving…';
  if (auditioning) stop();
  const prior = score;
  try {
    const data = await request('score', 'PUT', JSON.stringify({ score: next, revision }));
    if (data.revision !== revision) {
      if (history === 'undo') {
        undo.pop();
        redo.push(prior);
      } else {
        if (history === 'redo') redo.pop();
        else redo.length = 0;
        undo.push(prior);
        if (undo.length > 80) undo.shift();
      }
    }
    if (prior.parts.length !== next.parts.length) {
      muted.clear();
      solo = null;
    }
    selection = sel;
    paint(data);
    if (running) await start();
    return true;
  } catch (e) {
    $('saved').textContent = 'Not saved';
    error(e);
    return false;
  } finally {
    writing = false;
  }
}
function edit(fn, sel = selection) {
  const next = copy(score);
  fn(next, selection ? next.parts[selection.p]?.notes[selection.i] : null);
  return save(next, sel);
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
new ResizeObserver(lineUp).observe($('surface'));
const current = () => (selection ? score.parts[selection.p]?.notes[selection.i] : null);
function inspect() {
  const n = current();
  if (!n) selection = null;
  all('.sel').forEach((e) => e.classList.remove('sel'));
  if (n)
    all('[data-part="' + selection.p + '"][data-index="' + selection.i + '"]').forEach((e) =>
      e.classList.add('sel'),
    );
  $('selection').textContent = n
    ? score.parts[selection.p].name + '  /  Note ' + (selection.i + 1)
    : 'Select a note to edit';
  all('#inspector button,#inspector input,#inspector select').forEach((b) => (b.disabled = !n));
  $('lyric').value = n?.word || '';
  $('pitch').value = n ? name(n.pitch) : '–';
  const notes = n ? score.parts[selection.p].notes : [],
    i = selection?.i;
  const to = notes[i + 1]?.start ?? total();
  choices(
    'start',
    n
      ? Array.from({ length: total() }, (_, j) => [j, beatName(j)]).filter(([j]) =>
          i === 0 ? shiftVoice(score, selection.p, j) : place(notes, i, j, n.length, total()),
        )
      : [['', '–']],
    n?.start,
  );
  choices(
    'length',
    n ? Array.from({ length: to - n.start }, (_, j) => [j + 1, duration(j + 1)]) : [['', '–']],
    n?.length,
  );
}
function tune(delta) {
  const n = current();
  if (!n) return;
  const val = Math.min(96, Math.max(24, n.pitch + delta));
  if (val === n.pitch) return;
  sound.unlock().then(() => sound.ping(val));
  edit((_, x) => (x.pitch = val));
}
$('up').onclick = () => tune(1);
$('down').onclick = () => tune(-1);
$('lyric').onchange = () => {
  const word = $('lyric').value.trim();
  edit((_, n) => (n.word = word));
};
$('lyric').onkeydown = (e) => {
  if (e.key === 'Enter') e.target.blur();
};
$('length').onchange = () => edit((_, n) => (n.length = +$('length').value));
$('start').onchange = () => move(+$('start').value);
$('remove').onclick = () => edit((s) => s.parts[selection.p].notes.splice(selection.i, 1), null);

function duration(length) {
  return (
    { 1: '1/16', 2: '1/8', 4: '1/4', 6: '3/8', 8: '1/2', 12: '3/4', 16: '1 bar' }[length] ||
    length + '/16'
  );
}

// The first note takes its whole voice along, recordings included, unless it is moved `alone`.
function move(start, alone = false) {
  const { p, i } = selection;
  if (i === 0 && !alone) {
    const next = shiftVoice(score, p, start);
    if (!next) {
      msg('That would leave the song.');
      inspect();
    } else if (start !== current().start) save(next, selection);
    return;
  }
  const target = place(score.parts[p].notes, i, start, current().length, total());
  if (!target) {
    msg(
      start < 0 || start >= total()
        ? 'That would leave the song.'
        : 'That spot is taken. Choose an open beat or shorten the preceding note.',
    );
    inspect();
    return;
  }
  if (start === current().start) return;
  edit(
    (s) => {
      const notes = s.parts[p].notes;
      const [note] = notes.splice(i, 1);
      notes.splice(target.at, 0, { ...note, start, length: target.length });
    },
    { p, i: target.at },
  );
}

const bubble = el('div', { id: 'bubble', hidden: true });
const marker = el('div', { id: 'marker', hidden: true });
document.body.append(bubble, marker);
function hidePreview() {
  bubble.hidden = marker.hidden = true;
}
function preview(grid, start, pitch, target, whole = false) {
  const x = grid.ticks[start - grid.from],
    y = grid.yAt(pitch);
  marker.hidden = bubble.hidden = false;
  marker.classList.toggle('blocked', !target);
  marker.style.left = x + 'px';
  marker.style.top = y + 'px';
  marker.style.fontSize = grid.gap + 'px';
  bubble.textContent =
    beatName(start) +
    ' · ' +
    (whole
      ? 'whole melody'
      : target
        ? name(pitch) + ' · ' + duration(target.length)
        : 'Occupied');
  bubble.style.left =
    Math.max(4, Math.min(innerWidth - bubble.offsetWidth - 4, x - bubble.offsetWidth / 2)) + 'px';
  bubble.style.top = Math.max(4, Math.min(y, grid.top) - 38) + 'px';
}

// SVG whitespace belongs to the outer SVG. Choose the nearest staff, never
// a different voice just because its ledger lines reach into this space.
function insertion(e) {
  if (e.target.closest('.note,.clef,.meterSig,.barLine,.tie')) return;
  const rest = e.target.closest('.rest');
  const staves = all('#staff .staff');
  if (!staves.length) return;
  const staff = rest?.closest('.staff') || staffAt(e.clientX, e.clientY);
  const p = +staff.dataset.part,
    grid = geometry(staff);
  if (
    !rest &&
    (Math.abs(e.clientY - grid.center) > 4.5 * grid.gap ||
      e.clientX < grid.ticks[0] - grid.gap ||
      e.clientX > grid.ticks[16] + grid.gap)
  )
    return;
  const start = rest ? +rest.dataset.start : grid.from + nearest(grid.ticks, e.clientX);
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
    i: target.at,
  });
}

$('staff').onpointerdown = (e) => {
  if (e.button !== 0 || !e.isPrimary || writing || busy || drag) return;
  const staff = e.target.closest('.staff');
  if (e.target.closest('.clef')) {
    const picker = all('.clef-select')[+staff.dataset.part];
    picker.focus();
    picker.showPicker?.();
    return;
  }
  const g = e.target.closest('.note');
  const insert = g ? null : insertion(e);
  if (!g && !insert) return;
  e.preventDefault();
  document.activeElement.blur();
  hidePreview();
  if (writing) return;
  msg();
  const origin = { x: e.clientX, y: e.clientY, id: e.pointerId };
  if (g) {
    selection = { p: +g.dataset.part, i: +g.dataset.index };
    inspect();
    const { pitch, start } = current();
    sound.unlock().then(() => {
      if (!running) sound.ping(pitch);
    });
    // A note tied over a barline moves by its first notehead's bar.
    const own = '.staff[data-part="' + selection.p + '"][data-bar="' + Math.floor(start / 16) + '"]';
    drag = { ...origin, grid: geometry(document.querySelector('#staff ' + own)), pitch, start };
  } else {
    drag = { ...origin, insert };
  }
  $('staff').setPointerCapture(e.pointerId);
};

$('staff').onpointermove = (e) => {
  if (!drag) {
    if (busy || writing || e.pointerType === 'touch') return hidePreview();
    const pos = insertion(e);
    if (pos?.target) preview(pos.grid, pos.start, pos.pitch, pos.target);
    else hidePreview();
    return;
  }
  if (drag.id !== e.pointerId) return;
  const dx = e.clientX - drag.x,
    dy = drag.y - e.clientY;
  if (!drag.axis && Math.max(Math.abs(dx), Math.abs(dy)) < 5) return;
  if (drag.insert) return cancelDrag();
  // The first deliberate movement chooses the axis, so a timing edit never retunes a note.
  drag.axis ||= Math.abs(dx) > Math.abs(dy) ? 'time' : 'pitch';
  const n = current(),
    grid = drag.grid;
  if (drag.axis === 'time') {
    // Within its bar a note moves by how far you drag. In another bar it goes where you point.
    const over = geometry(staffAt(e.clientX, e.clientY, selection.p));
    drag.start =
      over.from === grid.from
        ? grid.from + shifted(grid.ticks, n.start - grid.from, dx)
        : over.from + nearest(over.ticks, e.clientX);
    drag.alone = e.altKey;
    const whole = selection.i === 0 && !drag.alone && score.parts[selection.p].notes.length > 1;
    const target = whole
      ? shiftVoice(score, selection.p, drag.start)
      : place(score.parts[selection.p].notes, selection.i, drag.start, n.length, total());
    preview(over, drag.start, n.pitch, target, whole && target);
  } else {
    const pitch = Math.max(24, Math.min(96, n.pitch + Math.round(dy / 9)));
    if (pitch !== drag.pitch) sound.ping(pitch);
    drag.pitch = pitch;
    $('pitch').value = name(pitch);
    preview(grid, n.start, pitch, n);
  }
};
function cancelDrag() {
  drag = null;
  hidePreview();
  inspect();
}
$('staff').onpointerup = (e) => {
  if (drag?.id !== e.pointerId) return;
  const { insert, axis, start, pitch, alone } = drag;
  drag = null;
  hidePreview();
  if (insert) addNote(insert);
  else if (axis === 'time') move(start, alone);
  else if (axis === 'pitch' && pitch !== current().pitch) edit((_, n) => (n.pitch = pitch));
  else inspect();
};
$('staff').onpointercancel = $('staff').onlostpointercapture = (e) => {
  if (e.pointerId === drag?.id) cancelDrag();
};
$('staff').onpointerleave = () => {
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
        'Click a rest or space to add. Drag sideways for time, up or down for pitch. The first note moves the whole melody (hold Option for it alone).' +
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
  if (!score || busy || writing || e.target.matches('input,select,textarea,[contenteditable]')) return;
  if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'z') {
    e.preventDefault();
    $(e.shiftKey ? 'redo' : 'undo').click();
  } else if (e.code === 'Space') {
    e.preventDefault();
    $('play').click();
  } else if (current() && ['ArrowLeft', 'ArrowRight'].includes(e.key)) {
    e.preventDefault();
    move(current().start + (e.key === 'ArrowLeft' ? -1 : 1), e.altKey);
  } else if (current() && ['ArrowUp', 'ArrowDown'].includes(e.key)) {
    e.preventDefault();
    tune((e.key === 'ArrowUp' ? 1 : -1) * (e.shiftKey ? 12 : 1));
  } else if (current() && ['Delete', 'Backspace'].includes(e.key)) {
    e.preventDefault();
    $('remove').click();
  }
});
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
async function addPart(notes, clips = []) {
  const p = score.parts.length;
  if (p >= 12) throw Error('This version supports up to twelve voices.');
  const ok = await edit(
    (s) => s.parts.push({ notes, clips, name: 'Voice ' + (p + 1) }),
    notes.length ? { p, i: 0 } : null,
  );
  if (ok) {
    selectTab('rec');
    if (notes.length) {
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
  if (busy || writing || launching) return;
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
async function refresh() {
  if (
    busy ||
    writing ||
    drag ||
    !score ||
    document.activeElement.matches('input,textarea,select,[contenteditable]')
  )
    return;
  const rev = await request('revision');
  if (!busy && !writing && rev !== revision) {
    const data = await request('score');
    if (busy || writing) return;
    stop();
    selection = solo = null;
    muted.clear();
    undo.length = redo.length = 0;
    paint(data);
  }
}
window.addEventListener('focus', () => refresh().catch(error));
window.addEventListener('pagehide', () => {
  sound.finish(true);
  stop();
});
for (const a of all('#export a')) a.href += '?song=' + song;
$('song').onchange = () => (location.search = '?song=' + $('song').value);
$('newSong').onclick = async () => {
  try {
    const made = await request('songs', 'POST', '{}');
    location.search = '?song=' + made.song;
  } catch (e) {
    error(e);
  }
};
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
    selection = data.score.parts[0]?.notes.length ? { p: 0, i: 0 } : null;
    paint(data);
    if (score.parts[0]?.notes.length) $('rhythm').value = '0';
    selectTab('rec');
    document.querySelector('[data-mode="takes"]').click();
    draw();
  })
  .catch(error);
