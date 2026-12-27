import { heard, render, secondAt, strike, tickAt } from './play.js';
let ctx,
  ready,
  startTime,
  duration,
  playing = false,
  repeat,
  plan = [],
  turns = 0,
  source,
  recording;
const audio = new Map();
export async function unlock() {
  if (!ctx) ctx = new AudioContext({ latencyHint: 'interactive' });
  await ctx.resume();
}
export async function load(name) {
  if (!name) return;
  if (!audio.has(name))
    audio.set(
      name,
      (async () => {
        const res = await fetch('/api/audio/' + name);
        if (!res.ok) throw Error('This take could not be opened.');
        return ctx.decodeAudioData(await res.arrayBuffer());
      })(),
    );
  try {
    return await audio.get(name);
  } catch (e) {
    audio.delete(name);
    throw e;
  }
}
let tap;
export function ping(pitch, sound = 'tine') {
  if (!ctx || ctx.state !== 'running') return;
  tap?.stop();
  tap = ctx.createBufferSource();
  tap.buffer = ctx.createBuffer(2, Math.round(ctx.sampleRate * 0.4), ctx.sampleRate);
  strike(tap.buffer.getChannelData(0), tap.buffer.getChannelData(1), ctx.sampleRate, { at: 0, hold: 0.24, pitch }, sound);
  tap.connect(ctx.destination);
  tap.start();
}
// `options`: the score, what of it sounds, how fast, and where in it: { score, mode, muted, solo, order, bars, speed, metronome, loop,
// from }. `order` is the bars as repeats have them; `bars` { from, to } only those; `from` the sixteenth to start on.
async function mix(options) {
  const { score, mode, bars, order, speed = 1 } = options;
  const names = mode === 'notes' ? [] : [...new Set(score.parts.flatMap((p) => p.clips.map((c) => c.audio)))];
  const takes = new Map(await Promise.all(names.map(async (n) => [n, (await load(n)).getChannelData(0)])));
  const plan = heard(score, { order, bars, speed });
  const sides = render(score, { ...options, rate: ctx.sampleRate, plan, takes });
  const buffer = ctx.createBuffer(2, sides[0].length, ctx.sampleRate);
  sides.forEach((side, i) => buffer.copyToChannel(side, i));
  return { buffer, plan };
}
// Where it is: the sixteenth of the song sounding, and how many times through, in passes and parts of one.
export function position() {
  if (!playing) return null;
  const elapsed = Math.max(0, ctx.currentTime - startTime);
  if (elapsed >= duration && !repeat) {
    stop();
    return null;
  }
  return { tick: tickAt(plan, elapsed % duration), pass: (ctx.currentTime - startTime) / duration };
}
export function stop() {
  source?.stop();
  source = null;
  playing = false;
}
function run(made, when, loop, from = 0) {
  const skip = from ? secondAt(made.plan, from) : 0;
  plan = made.plan;
  startTime = when - skip;
  duration = made.buffer.duration;
  repeat = loop;
  source = ctx.createBufferSource();
  source.buffer = made.buffer;
  source.loop = loop;
  source.connect(ctx.destination);
  source.start(when, skip);
  playing = true;
}
export async function play(options) {
  await unlock();
  const turn = ++turns;
  const made = await mix(options);
  // Asked for something else meanwhile.
  if (turn !== turns) return;
  stop();
  run(made, ctx.currentTime + 0.025, options.loop, options.from);
}
export async function file(options) {
  await unlock();
  const { buffer } = await mix(options);
  return wav([buffer.getChannelData(0), buffer.getChannelData(1)], ctx.sampleRate);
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
  const made = await mix(options),
    { buffer } = made;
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
    const start = dictate ? when : when + buffer.duration + offset;
    const length = dictate ? sr * 12 : buffer.length * passes;
    if (!dictate) {
      run(made, when, true);
      source.stop(when + buffer.duration * (passes + 1));
    }
    const samples = await new Promise((resolve, reject) => {
      recording = { node, cancel: () => resolve(null) };
      stream.getAudioTracks()[0].onended = () => reject(Error('The microphone disconnected.'));
      node.onprocessorerror = () => reject(Error('Audio capture interrupted. Try again.'));
      node.port.onmessage = (e) => resolve(e.data);
      node.port.postMessage({ frame: Math.round(start * sr), length });
      timeout = setTimeout(
        () => reject(Error('The microphone timed out. Please try again.')),
        (length / sr + buffer.duration + 4) * 1000,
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
