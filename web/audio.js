// Sound as it is asked for. Nothing is mixed beforehand: each note is struck a moment before it is due, and kept, since the same
// ones come again; recordings are fetched and decoded while the page opens. So a press sounds at once, however long the song.
import { cues, heard, render, ringing, secondAt, seconds, stretched, strike, tickAt } from './play.js';
let ctx,
  master,
  ready,
  live = null,
  turns = 0,
  recording;
const audio = new Map(),
  slowed = new Map(),
  struck = new Map();
// Made while the page opens, asleep until the first press: making one takes the browser a while.
function context() {
  if (ctx) return ctx;
  ctx = new AudioContext({ latencyHint: 'interactive' });
  // Many voices at once stay under what the speakers can take. The node turns up by itself what it holds down: undone after it.
  const limit = new DynamicsCompressorNode(ctx, { threshold: -6, knee: 0, ratio: 20, attack: 0.002, release: 0.12 });
  const level = new GainNode(ctx, { gain: 0.68 });
  limit.connect(level).connect(ctx.destination);
  master = limit;
  return ctx;
}
export async function unlock() {
  if (context().state !== 'running') await ctx.resume();
}
export async function load(name) {
  if (!name) return;
  if (!audio.has(name))
    audio.set(
      name,
      (async () => {
        const res = await fetch('/api/audio/' + name);
        if (!res.ok) throw Error('This take could not be opened.');
        const buffer = await context().decodeAudioData(await res.arrayBuffer());
        // Here already for whoever can't wait.
        audio.get(name).buffer = buffer;
        return buffer;
      })(),
    );
  try {
    return await audio.get(name);
  } catch (e) {
    audio.delete(name);
    throw e;
  }
}
const takesOf = (score) => [...new Set(score.parts.flatMap((p) => p.clips.map((c) => c.audio)))];
// Fetches and strikes what the song needs before it is asked for, a little at a time between other things.
let warming;
export function preload(score) {
  for (const name of takesOf(score)) load(name).catch(() => {});
  clearTimeout(warming);
  context();
  const wanted = new Map();
  for (const part of score.parts) {
    const sound = part.sound ?? 'tine';
    // Pressed, then played.
    for (const n of part.notes) wanted.set(sound + n.pitch, { sound, pitch: n.pitch, hold: 0.24 });
  }
  for (const e of cues(score, { plan: heard(score), mode: 'notes' }).notes) wanted.set(keyOf(e), e);
  const list = [...wanted.values()].slice(0, KEPT - 100);
  const next = () => {
    const until = performance.now() + 4;
    while (list.length && performance.now() < until) note(list.shift());
    if (list.length) warming = setTimeout(next, 16);
  };
  warming = setTimeout(next, 60);
}
const KEPT = 600;
const held = (e) => Math.max(0.01, Math.round(e.hold * 100) / 100);
const keyOf = (e) => [e.sound, e.pitch, e.to, held(e)].join();
// One note as a sound of its own, struck once and kept.
function note(e) {
  const hold = held(e),
    key = keyOf(e);
  let buffer = struck.get(key);
  if (buffer) struck.delete(key);
  else {
    buffer = ctx.createBuffer(1, Math.ceil(ringing({ hold }, e.sound) * ctx.sampleRate) + 1, ctx.sampleRate);
    const side = buffer.getChannelData(0);
    strike(side, new Float32Array(side.length), ctx.sampleRate, { at: 0, hold, pitch: e.pitch, to: e.to }, e.sound);
  }
  // The ones heard last are kept.
  struck.set(key, buffer);
  if (struck.size > KEPT) struck.delete(struck.keys().next().value);
  return buffer;
}
function sounding(buffer, gain, pan, out) {
  const source = new AudioBufferSourceNode(ctx, { buffer }),
    level = new GainNode(ctx, { gain });
  // Not the panner's equal power: a voice in the middle is as loud as in a file.
  source.connect(level);
  if (pan) level.connect(new StereoPannerNode(ctx, { pan })).connect(out);
  else level.connect(out);
  return source;
}
let tap = null;
export function ping(pitch, sound = 'tine') {
  const strikeNow = () => {
    const out = new GainNode(ctx);
    out.connect(master);
    const source = sounding(note({ sound, pitch, hold: 0.24 }), 1, 0, out);
    hush(tap);
    tap = { out, sources: new Set([source]) };
    source.start();
  };
  // Already awake: this very moment.
  if (context().state === 'running') strikeNow();
  else ctx.resume().then(strikeNow);
}
// Silent in a hundredth of a second: cut dead, a sound clicks.
function hush(what) {
  if (!what) return;
  const now = ctx.currentTime;
  what.out.gain.setTargetAtTime(0, now, 0.004);
  for (const source of what.sources) source.stop(now + 0.03);
}

const AHEAD = 0.25;
function schedule() {
  const run = live;
  if (!run) return;
  const now = ctx.currentTime,
    // A page out of sight is woken once a second at most.
    until = now + (document.hidden ? 2.5 : AHEAD);
  for (;;) {
    if (run.next >= run.all.length) {
      if (!run.loop || !run.all.length || !(run.duration > 0)) break;
      [run.next, run.lap] = [0, run.lap + 1];
    }
    const e = run.all[run.next],
      when = run.startTime + run.lap * run.duration + e.at;
    if (when >= until || when >= run.stopAt) break;
    run.next++;
    const late = Math.max(0, now - when),
      length = e.audio ? e.length : ringing(e, e.sound);
    if (late >= length) continue;
    let source;
    if (e.audio) {
      source = sounding(run.takes.get(e.audio), e.gain, e.pan, run.out);
      source.start(when + late, e.from + late, length - late);
    } else {
      source = sounding(note(e), e.level, e.pan, run.out);
      source.start(when + late, late);
    }
    run.sources.add(source);
    source.onended = () => run.sources.delete(source);
  }
}
setInterval(schedule, 60);

// `options`: the score, what of it sounds, how fast, and where in it: { score, mode, muted, solo, order, bars, speed, metronome, loop,
// from }. `order` is the bars as repeats have them; `bars` { from, to } only those; `from` the sixteenth to start on.
function begin(options, takes, when, stopAt = Infinity) {
  const { score, bars, order, speed = 1, from = 0 } = options;
  const plan = heard(score, { order, bars, speed }),
    { notes, takes: sung } = cues(score, { ...options, plan });
  const out = new GainNode(ctx);
  out.connect(master);
  const all = [...notes, ...sung].sort((a, b) => a.at - b.at);
  live = { plan, all, takes, out, sources: new Set(), next: 0, lap: 0, loop: !!options.loop, duration: seconds(plan), stopAt };
  live.startTime = when - (from ? secondAt(plan, from) : 0);
  schedule();
}
// Each recording's sound at this speed: at once where they are here, else when they are.
function buffers({ score, mode, speed = 1 }) {
  const names = mode === 'notes' ? [] : takesOf(score);
  const slower = (name, buffer) => {
    if (speed === 1) return buffer;
    const key = name + speed;
    if (!slowed.has(key)) {
      const data = stretched(buffer.getChannelData(0), speed, buffer.sampleRate);
      const made = ctx.createBuffer(1, data.length, buffer.sampleRate);
      made.getChannelData(0).set(data);
      slowed.set(key, made);
    }
    return slowed.get(key);
  };
  if (names.every((n) => audio.get(n)?.buffer)) return new Map(names.map((n) => [n, slower(n, audio.get(n).buffer)]));
  return Promise.all(names.map(async (n) => [n, slower(n, await load(n))])).then((found) => new Map(found));
}
export async function play(options) {
  const turn = ++turns;
  if (context().state !== 'running') await ctx.resume();
  let takes = buffers(options);
  if (takes instanceof Promise) takes = await takes;
  // Asked for something else meanwhile.
  if (turn !== turns) return;
  hush(live);
  begin(options, takes, ctx.currentTime + 0.01);
}
// Where it is: the sixteenth of the song sounding, and how many times through, in passes and parts of one.
export function position() {
  if (!live) return null;
  const elapsed = Math.max(0, ctx.currentTime - live.startTime),
    { duration, loop, plan } = live;
  if (elapsed >= duration && !loop) {
    // What was struck last rings on.
    live = null;
    return null;
  }
  return { tick: tickAt(plan, elapsed % duration), pass: (ctx.currentTime - live.startTime) / duration };
}
export function stop() {
  turns++;
  hush(live);
  live = null;
}
export async function file(options) {
  const { score, mode, bars, order, speed = 1 } = options;
  context();
  const names = mode === 'notes' ? [] : takesOf(score);
  const takes = new Map(await Promise.all(names.map(async (n) => [n, (await load(n)).getChannelData(0)])));
  return wav(render(score, { ...options, rate: ctx.sampleRate, plan: heard(score, { order, bars, speed }), takes }), ctx.sampleRate);
}
// A WAV of one channel, or of several.
export function wav(samples, sr) {
  const sides = samples[0]?.length === undefined ? [samples] : samples,
    n = sides.length,
    size = sides[0].length * n * 2;
  const b = new ArrayBuffer(44 + size),
    v = new DataView(b);
  function str(i, s) {
    for (const c of s) v.setUint8(i++, c.charCodeAt(0));
  }
  function put(i, n, long = false) {
    long ? v.setUint32(i, n, true) : v.setUint16(i, n, true);
  }
  str(0, 'RIFF');
  put(4, b.byteLength - 8, true);
  str(8, 'WAVEfmt ');
  put(16, 16, true);
  put(20, 1);
  put(22, n);
  put(24, sr, true);
  put(28, sr * 2 * n, true);
  put(32, 2 * n);
  put(34, 16);
  str(36, 'data');
  put(40, size, true);
  sides.forEach((side, k) =>
    side.forEach((x, i) => v.setInt16(44 + 2 * (i * n + k), 32767 * Math.max(-1, Math.min(1, x)), true)),
  );
  return new Blob([b], { type: 'audio/wav' });
}
export function finish(cancel = false) {
  if (!recording) return;
  if (cancel) recording.cancel();
  else recording.node.port.postMessage({ finish: true });
}
export async function record(options, passes, dictate, onStart) {
  await unlock();
  stop();
  if (!navigator.mediaDevices?.getUserMedia || !ctx.audioWorklet)
    throw Error('Microphone unavailable here. Open this local address in Chrome or import a file.');
  if (!ready)
    ready = ctx.audioWorklet.addModule('/mic.js').catch((e) => {
      ready = null;
      throw e;
    });
  await ready;
  const takes = await buffers(options),
    duration = seconds(heard(options.score, options));
  const stream = await navigator.mediaDevices.getUserMedia({
    audio: { channelCount: 1, echoCancellation: false, noiseSuppression: false, autoGainControl: false },
  });
  let input, node, timeout;
  try {
    input = ctx.createMediaStreamSource(stream);
    node = new AudioWorkletNode(ctx, 'mic', { numberOfOutputs: 1, outputChannelCount: [1] });
    input.connect(node);
    node.connect(ctx.destination); // Worklet emits silence. No live mic feedback.
    const when = ctx.currentTime + 0.11,
      sr = ctx.sampleRate;
    // Align the microphone to what reaches the headphones, when the browser exposes latency.
    const offset = Math.min(0.32, (ctx.outputLatency || 0) + (ctx.baseLatency || 0));
    const start = dictate ? when : when + duration + offset;
    const length = dictate ? sr * 12 : Math.round(duration * sr) * passes;
    if (!dictate) {
      begin({ ...options, loop: true, from: 0 }, takes, when, when + duration * (passes + 1));
    }
    const samples = await new Promise((resolve, reject) => {
      recording = { node, cancel: () => resolve(null) };
      stream.getAudioTracks()[0].onended = () => reject(Error('The microphone disconnected.'));
      node.onprocessorerror = () => reject(Error('Audio capture interrupted. Try again.'));
      node.port.onmessage = (e) => resolve(e.data);
      node.port.postMessage({ frame: Math.round(start * sr), length });
      timeout = setTimeout(
        () => reject(Error('The microphone timed out. Please try again.')),
        (length / sr + duration + 4) * 1000,
      );
      onStart(start, sr);
    });
    return samples?.length ? wav(samples, sr) : null;
  } finally {
    clearTimeout(timeout);
    stream.getTracks().forEach((t) => t.stop());
    input?.disconnect();
    node?.disconnect();
    recording = null;
    stop();
  }
}
