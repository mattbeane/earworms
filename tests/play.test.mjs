import test from 'node:test';
import assert from 'node:assert/strict';
import * as P from '../web/play.js';

const song = (more = {}, notes = [{ pitch: 69, start: 0, length: 4 }]) => ({
  bpm: 60,
  bars: 2,
  parts: [{ name: 'A', clips: [], notes }],
  ...more,
});
const near = (a, b, by = 1e-6) => assert.ok(Math.abs(a - b) < by, a + ' is not ' + b);

test('bars are laid out as they are heard, at their own tempo and meter', () => {
  const plan = P.heard(song({ tempos: [{ bar: 1, bpm: 120 }], meters: [{ bar: 0, beats: 3, unit: 4 }] }), { order: [0, 0, 1] });
  assert.deepEqual(plan.map((s) => [s.bar, s.at]), [[0, 0], [0, 3], [1, 6]]);
  near(P.seconds(plan), 7.5);
  near(P.tickAt(plan, 4), 4);
  near(P.tickAt(plan, 7), 20);
  near(P.secondAt(plan, 16), 6.5);
  near(P.seconds(P.heard(song(), { bars: { from: 1, to: 1 }, speed: 0.5 })), 8);
});
test('eighths swing, triplets and quarters do not', () => {
  assert.deepEqual([0, 2, 4, 6].map((x) => P.swung(x, 75)), [0, 3, 4, 7]);
  near(P.swung(8 / 3, 67), 8 / 3);
  assert.equal(P.swung(2, 50), 2);
});
test('marks shorten, repeat and slide notes; dynamics and hairpins carry', () => {
  const plan = P.heard(song());
  const does = (note, more) => {
    const s = song({}, [{ pitch: 60, start: 0, length: 4, ...note }, { pitch: 64, start: 4, length: 4 }]);
    Object.assign(s.parts[0], more);
    return P.events(s, s.parts[0], plan);
  };
  near(does({ marks: ['staccato'] })[0].hold, 0.5);
  assert.ok(does({ marks: ['trill'] }).length > 10);
  assert.equal(does({ marks: ['slide'] })[0].to, 64);
  assert.deepEqual(does({ chord: [64, 67], grace: [62] }).map((e) => e.pitch), [62, 60, 64, 67, 64]);
  const [soft, still] = does({ dynamic: 'p' });
  assert.ok(soft.level < 0.7 && still.level === soft.level);
  const [low, high] = does({}, { spans: [{ kind: 'crescendo', start: 0, end: 8 }] });
  assert.ok(high.level > low.level);
});
test('every sound sounds, at its pitch, on its side', () => {
  const rate = 24000;
  for (const sound of P.SOUND_NAMES) {
    const s = song({}, undefined);
    Object.assign(s.parts[0], { sound, pan: -1 });
    const [left, right] = P.render(s, { rate, plan: P.heard(s) });
    assert.equal(left.length, 8 * rate);
    const peak = left.reduce((m, v) => Math.max(m, Math.abs(v)), 0);
    assert.ok(peak > 0.05 && peak <= 0.9001, sound + ' ' + peak);
    assert.ok(right.every((v) => v === 0));
    // Its strongest cycle is 440 Hz or a multiple: compare with itself one cycle on.
    const lag = Math.round(rate / 440 * 2);
    let like = 0, all = 0;
    for (let i = 4000; i < 9000; i++) (like += left[i] * left[i + lag]), (all += left[i] ** 2);
    assert.ok(like / all > 0.75, sound + ' ' + like / all);
  }
});
test('a recording lands where its clip says, repeats with its bar, and keeps its pitch when slower', () => {
  const rate = 8000,
    s = song({ bpm: 120 }, []);
  const take = Float32Array.from({ length: 4 * rate }, (_, i) => (i >= rate && i < 1.5 * rate ? Math.sin((2 * Math.PI * 200 * i) / rate) : 0));
  s.parts[0].clips = [{ audio: 'x', at: 0, start: 0, bars: 2, offset: 2 }];
  const takes = new Map([['x', take]]);
  const first = (side) => side.findIndex((v) => Math.abs(v) > 0.05) / rate;
  const [plain] = P.render(s, { rate, plan: P.heard(s), takes });
  near(first(plain), 1.25, 0.01);
  const [twice] = P.render(s, { rate, plan: P.heard(s, { order: [1, 0, 0] }), takes });
  near(first(twice), 3.25, 0.01);
  const [slow] = P.render(s, { rate, plan: P.heard(s, { speed: 0.5 }), takes, speed: 0.5 });
  near(first(slow), 2.5, 0.06);
  const mid = slow.slice(2.6 * rate, 3.3 * rate);
  const crossings = mid.filter((v, i) => i && v >= 0 !== mid[i - 1] >= 0).length;
  near(crossings / 2 / 0.7, 200, 12);
});
test('the metronome clicks on every beat', () => {
  const s = song({ bpm: 120, bars: 1 }, []);
  const [left] = P.render(s, { rate: 8000, plan: P.heard(s), metronome: true });
  for (const beat of [0, 1, 2, 3]) assert.ok(left.slice(beat * 4000, beat * 4000 + 300).some((v) => Math.abs(v) > 0.05));
});
