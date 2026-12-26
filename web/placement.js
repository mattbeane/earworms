// Positions in the score are sixteenths, but printed note spacing is not linear.
const clamp = (lo, x, hi) => Math.max(lo, Math.min(hi, x));
const degrees = [0, 2, 4, 5, 7, 9, 11];
const bottom = { treble: 30, alto: 24, tenor: 22, bass: 18 }; // E4, F3, D3, G2

export function staffPitch(clef, steps) {
  const d = clamp(7, bottom[clef] + steps, 49);
  return (Math.floor(d / 7) + 1) * 12 + degrees[d % 7];
}

export function staffStep(pitch, clef) {
  const degree = degrees.findLastIndex((n) => n <= pitch % 12);
  return (Math.floor(pitch / 12) - 1) * 7 + degree - bottom[clef];
}

// Leave all other notes and their words alone. Only the moved/inserted note
// can shrink, and only when the following note or the barline is in the way.
export function place(notes, index, start, length, total = 16) {
  if (!Number.isInteger(start) || start < 0 || start >= total) return null;
  let end = total;
  let at = 0;
  for (const [i, n] of notes.entries()) {
    if (i === index) continue;
    if (n.start > start) {
      end = n.start;
      break;
    }
    if (n.start + n.length > start) return null;
    at++;
  }
  return { start, length: Math.min(length, end - start), at };
}

// The whole voice moved so that its first note starts at `start`, its recordings with it, the song longer if it has to be.
// Null where it can't go. The score given stays as it was.
export function shiftVoice(score, p, start) {
  const first = score.parts[p].notes[0];
  if (!first || !Number.isInteger(start) || start < 0) return null;
  const by = start - first.start;
  const next = structuredClone(score);
  const part = next.parts[p];
  for (const n of part.notes) n.start += by;
  const last = part.notes.at(-1);
  const bars = Math.max(score.bars, Math.ceil((last.start + last.length) / 16));
  if (bars > 128) return null;
  for (const c of part.clips) {
    c.offset = (c.offset || 0) + by;
    // A recording that ran to the end of the song still does.
    if (c.at + c.bars === score.bars) c.bars += bars - score.bars;
  }
  next.bars = bars;
  return next;
}

export function interpolate(anchors) {
  const ticks = Array(17);
  let left = 0;
  for (let right = 0; right <= 16; right++) {
    if (!Number.isFinite(anchors[right])) continue;
    ticks[right] = anchors[right];
    for (let j = left + 1; j < right; j++)
      ticks[j] = ticks[left] + ((j - left) / (right - left)) * (ticks[right] - ticks[left]);
    left = right;
  }
  return ticks;
}

export function nearest(ticks, x) {
  let best = 0;
  for (let i = 1; i < 16; i++) if (Math.abs(ticks[i] - x) < Math.abs(ticks[best] - x)) best = i;
  return best;
}

export function shifted(ticks, start, dx) {
  const tick = nearest(ticks, ticks[start] + dx);
  if (tick === start && Math.abs(dx) >= 12) return clamp(0, start + Math.sign(dx), 15);
  return tick;
}

export function geometry(staff) {
  const lines = [...staff.querySelectorAll(':scope > path')]
    .slice(0, 5)
    .map((v) => v.getBoundingClientRect());
  const gap = (lines[4].top - lines[0].top) / 4;
  const anchors = { 16: lines[4].right - gap };
  // Each bar has a grid of its own: `from` is the sixteenth it starts on.
  const from = 16 * (+staff.dataset.bar || 0);
  // Use the same time columns for every part, even a blank staff under a busy melody.
  for (const e of staff.closest('.measure').querySelectorAll('[data-start]')) {
    const tick = e.dataset.start - from;
    if (anchors[tick] !== undefined && e.classList.contains('rest')) continue;
    const shape = e.querySelector('.notehead') || e.querySelector('use') || e;
    const r = shape.getBoundingClientRect();
    anchors[tick] = r.left + r.width / 2;
  }
  const ticks = interpolate(anchors);
  const clef = staff.dataset.clef;
  return {
    ticks,
    from,
    left: lines[4].left,
    right: lines[4].right,
    clef,
    gap,
    center: lines[2].top,
    top: lines[0].top,
    base: lines[4].top,
    pitchAt: (y) => staffPitch(clef, Math.round(((lines[4].top - y) * 2) / gap)),
    yAt: (pitch) => lines[4].top - (staffStep(pitch, clef) * gap) / 2,
  };
}
