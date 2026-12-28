// Where a delay between a press and its sound comes from: one note by each way there is to the speakers. The page times how long it
// takes to hand the sound over; how long it then takes to be heard only a person can say.
import { strike } from './play.js';
import { wav } from './audio.js';

const RATE = 48000;
const samples = new Float32Array(RATE * 0.4);
strike(samples, new Float32Array(samples.length), RATE, { at: 0, hold: 0.24, pitch: 69 }, 'tine');
const bufferIn = (ctx) => {
  const buffer = ctx.createBuffer(1, samples.length, RATE);
  buffer.getChannelData(0).set(samples);
  return buffer;
};
const from = (ctx, buffer, out = ctx.destination) => {
  const source = ctx.createBufferSource();
  source.buffer = buffer;
  source.connect(out);
  source.start();
  return source;
};

// 1: as Earworms does. One context, awake from the first press on, through a limiter.
const awake = new AudioContext({ latencyHint: 'interactive' }),
  awakeNote = bufferIn(awake),
  limit = new DynamicsCompressorNode(awake, { threshold: -6, knee: 0, ratio: 20, attack: 0.002, release: 0.12 });
limit.connect(awake.destination);
// 2: asleep between presses.
const asleep = new AudioContext(),
  asleepNote = bufferIn(asleep);
// 4: a file in a media element.
const file = new Audio(URL.createObjectURL(wav(samples, RATE)));
file.preload = 'auto';

const WAYS = {
  A: async () => {
    if (awake.state !== 'running') await awake.resume();
    from(awake, awakeNote, limit);
  },
  B: async () => {
    await asleep.resume();
    from(asleep, asleepNote).onended = () => asleep.suspend();
  },
  C: () => {
    const ctx = new AudioContext();
    from(ctx, bufferIn(ctx)).onended = () => ctx.close();
  },
  D: () => {
    file.currentTime = 0;
    return file.play();
  },
  E: () => fetch('/api/sound-check/play', { method: 'POST', headers: { 'X-Earworms': 'local' } }),
};
const said = {};
for (const [name, play] of Object.entries(WAYS)) {
  const row = document.createElement('li'),
    note = Object.assign(document.createElement('button'), { className: 'note', textContent: name }),
    says = Object.assign(document.createElement('div'), { className: 'says' });
  said[name] = { heard: null, presses: 0, handed: [] };
  note.onpointerdown = async () => {
    const pressed = performance.now();
    note.classList.add('flash');
    setTimeout(() => note.classList.remove('flash'), 120);
    said[name].presses++;
    try {
      await play();
      said[name].handed.push(Math.round(performance.now() - pressed));
    } catch (e) {
      said[name].error = String(e);
    }
  };
  for (const [value, label] of [
    ['at once', 'At once'],
    ['late', 'Late'],
    ['nothing', 'Heard nothing'],
  ]) {
    const say = Object.assign(document.createElement('button'), { textContent: label });
    say.setAttribute('aria-pressed', 'false');
    say.onclick = async () => {
      said[name].heard = value;
      for (const each of says.children) each.setAttribute('aria-pressed', String(each === say));
      const left = Object.values(said).filter((s) => !s.heard).length;
      const body = JSON.stringify({ said, browser: navigator.userAgent, latency: { base: awake.baseLatency, output: awake.outputLatency } });
      const kept = await fetch('/api/sound-check', {
        method: 'POST',
        headers: { 'X-Earworms': 'local', 'Content-Type': 'application/json' },
        body,
      }).catch(() => null);
      document.getElementById('done').textContent = !kept?.ok
        ? 'That could not be saved. Tell Pi which letters were late.'
        : left
          ? left + ' to go.'
          : 'Saved. Tell Pi you’re done.';
    };
    says.append(say);
  }
  row.append(note, says);
  document.getElementById('ways').append(row);
}
document.getElementById('back').href = '/' + location.search;
