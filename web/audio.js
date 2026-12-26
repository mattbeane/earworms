let ctx,
  ready,
  startTime,
  duration,
  playing = false,
  repeat,
  range = null,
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
function tine(out, offset, hold, midi, level) {
  const sr = ctx.sampleRate,
    f = 440 * 2 ** ((midi - 69) / 12);
  const start = Math.round(sr * offset);
  for (let i = 0; i < (hold + 0.14) * sr && i + start < out.length; i++) {
    const t = i / sr,
      ph = 2 * Math.PI * f * t;
    const env = (1 - Math.exp(-t / 0.004)) * Math.exp(-1.55 * t - Math.max(t - hold * 0.86, 0) / 0.035);
    out[i + start] +=
      level *
      env *
      (Math.sin(ph) +
        0.73 * Math.sin(2 * ph) * Math.exp(-2 * t) +
        0.39 * Math.sin(3 * ph) * Math.exp(-3 * t) +
        0.24 * Math.sin(6.02 * ph) * Math.exp(-8 * t));
  }
}
let tap;
export function ping(pitch) {
  if (!ctx || ctx.state !== 'running') return;
  tap?.stop();
  tap = ctx.createBufferSource();
  tap.buffer = ctx.createBuffer(1, Math.round(ctx.sampleRate * 0.35), ctx.sampleRate);
  tine(tap.buffer.getChannelData(0), 0, 0.22, pitch, 0.25);
  tap.connect(ctx.destination);
  tap.start();
}
async function mix(score, mode, muted, solo) {
  const sr = ctx.sampleRate,
    tick = 15 / score.bpm;
  const result = ctx.createBuffer(1, Math.round(sr * 16 * score.bars * tick), sr),
    out = result.getChannelData(0);
  await Promise.all(
    score.parts.map(async (p, i) => {
      if (solo != null ? i !== solo : muted.has(i)) return;
      if (mode !== 'notes')
        for (const c of p.clips) {
          const data = (await load(c.audio)).getChannelData(0),
            bar = sr * 16 * tick,
            from = Math.round(c.start * bar - (c.offset || 0) * sr * tick),
            to = Math.round(c.at * bar),
            n = Math.min(Math.round(c.bars * bar), data.length - from, out.length - to);
          for (let j = Math.max(0, -from); j < n; j++) out[to + j] += data[from + j] * 0.72;
        }
      if (mode !== 'takes' || !p.clips.length)
        for (const n of p.notes) tine(out, n.start * tick, n.length * tick, n.pitch, 0.26);
    }),
  );
  let peak = 0;
  for (const v of out) peak = Math.max(peak, Math.abs(v));
  if (peak > 0.9) for (let i = 0; i < out.length; i++) out[i] *= 0.9 / peak;
  return result;
}
export function position() {
  if (!playing) return null;
  const elapsed = ctx.currentTime - startTime;
  if (range) {
    // Where in the whole song some bars of it are, over and over or once.
    const length = range.to - range.from;
    if (elapsed >= length && !repeat) {
      stop();
      return null;
    }
    return (range.from + (Math.max(0, elapsed) % length)) / duration;
  }
  if (elapsed >= duration && !repeat) {
    stop();
    return null;
  }
  return elapsed / duration;
}
export function stop() {
  source?.stop();
  source = null;
  playing = false;
}
function run(buffer, when, loop, bars = null) {
  startTime = when;
  duration = buffer.duration;
  repeat = loop;
  source = ctx.createBufferSource();
  source.buffer = buffer;
  source.loop = loop;
  source.connect(ctx.destination);
  range = bars && {
    from: (bars.from / bars.of) * buffer.duration,
    to: (bars.to / bars.of) * buffer.duration,
  };
  if (range) {
    source.loopStart = range.from;
    source.loopEnd = range.to;
    if (loop) source.start(when, range.from);
    else source.start(when, range.from, range.to - range.from);
  } else source.start(when);
  playing = true;
}
export async function play(options) {
  await unlock();
  stop();
  const buffer = await mix(...options.mix);
  run(buffer, ctx.currentTime + 0.025, options.loop, options.bars);
}
export function wav(samples, sr) {
  const b = new ArrayBuffer(44 + samples.length * 2),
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
  put(22, 1);
  put(24, sr, true);
  put(28, sr * 2, true);
  put(32, 2);
  put(34, 16);
  str(36, 'data');
  put(40, samples.length * 2, true);
  samples.forEach((n, i) => v.setInt16(44 + 2 * i, 32767 * Math.max(-1, Math.min(1, n)), true));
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
  const buffer = await mix(...options.mix);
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
      if (!options.mix[0].parts.length) {
        const clicks = buffer.getChannelData(0);
        const beats = 4 * options.mix[0].bars;
        for (let beat = 0; beat < beats; beat++)
          tine(clicks, (beat * buffer.duration) / beats, 0.02, beat % 4 ? 76 : 84, 0.18);
      }
      run(buffer, when, true);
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
