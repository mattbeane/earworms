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
export function place(notes, index, start, length) {
  if (!Number.isInteger(start) || start < 0 || start >= 16) return null;
  let end = 16;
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
  // Use the same time columns for every part, even a blank staff under a busy melody.
  for (const e of staff.closest('svg').querySelectorAll('[data-start]')) {
    if (anchors[e.dataset.start] !== undefined && e.classList.contains('rest')) continue;
    const shape = e.querySelector('.notehead') || e.querySelector('use') || e;
    const r = shape.getBoundingClientRect();
    anchors[e.dataset.start] = r.left + r.width / 2;
  }
  const ticks = interpolate(anchors);
  const clef = staff.dataset.clef;
  return {
    ticks,
    clef,
    gap,
    center: lines[2].top,
    top: lines[0].top,
    base: lines[4].top,
    pitchAt: (y) => staffPitch(clef, Math.round(((lines[4].top - y) * 2) / gap)),
    yAt: (pitch) => lines[4].top - (staffStep(pitch, clef) * gap) / 2,
  };
}
