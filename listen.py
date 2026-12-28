"""
What was sung: one note for each syllable, from a pitch tracker, a speech model and an aligner that finds each letter.

A sung line slides, scoops and falls, so its pitch alone doesn't say where notes are. Its syllables do. Where no words are
heard (humming, scat), dips in loudness and settled pitches say it instead.
"""

import re
from dataclasses import dataclass
from functools import lru_cache
from itertools import pairwise

import numpy as np
from scipy import ndimage, signal

HEARING = 16000  # what both models listen at
VOWELS = "aeiouy"


@dataclass
class Sung:
    """A note as sung: onset and end in seconds, its pitch, and the syllable on it ("re-" when its word goes on)."""

    start: float
    end: float
    pitch: int
    word: str = ""


# ---- Syllables


@lru_cache(maxsize=1)
def pronunciations():
    import cmudict

    return cmudict.dict()


def spoken_vowels(word):
    """The index of the first letter of each vowel that is heard in a word: r-e-p-o-rt, r-e-a-l-i-t-y, e-dge."""
    letters = re.sub(r"[^a-z]", "", word.lower())
    known = pronunciations().get(re.sub(r"[^a-z']", "", word.lower().replace("’", "'")))
    if not known:
        found = [m.start() for m in re.finditer(r"[aeiou]+|(?<=[^aeiou])y+", letters)]
        if len(found) > 1 and re.search(r"[^aeiouyl]e$", letters):
            found.pop()
        return found or [0]
    phones = [re.sub(r"\d", "", p) for p in known[0]]
    is_vowel = [p[0] in "AEIOU" for p in phones]
    # The cheapest pairing of letters with sounds, vowels with vowels.
    n, m = len(letters), len(phones)
    cost = np.full((n + 1, m + 1), np.inf)
    cost[0, 0] = 0
    came = {}
    for i in range(n + 1):
        for j in range(m + 1):
            steps = []
            if i:
                # A silent letter: likelier after another of its kind, or an e.
                after = i > 1 and (letters[i - 2] in VOWELS) == (letters[i - 1] in VOWELS)
                steps.append((cost[i - 1, j] + (0.5 if after or letters[i - 1] == "e" else 0.8), 0))
            if j:
                steps.append((cost[i, j - 1] + 1.2, 1))
            if i and j:
                a, p = letters[i - 1], phones[j - 1]
                if is_vowel[j - 1]:
                    pair = 0 if a in VOWELS else (0.6 if a in "wr" else 3)
                elif a in "aeiou":
                    pair = 3
                else:
                    pair = 0 if a.upper() == p[0] else 0.3
                steps.append((cost[i - 1, j - 1] + pair, 2))
            if steps:
                cost[i, j], came[i, j] = min(steps)
    found, i, j = [], n, m
    while i or j:
        step = came[i, j]
        if step == 2 and is_vowel[j - 1]:
            found.append(i - 1)
        i, j = i - (step != 1), j - (step != 0)
    return sorted(found) or [0]


def syllables(word):
    """`(text, index of its vowel among the word's letters)` for each syllable of a word: "re-", "port"."""
    vowels = spoken_vowels(word)
    at = [i for i, c in enumerate(word) if re.match(r"[a-zA-Z]", c)]
    letters = re.sub(r"[^a-z]", "", word.lower())
    cuts = [0]
    for a, b in pairwise(vowels):
        cut = b
        # One consonant goes with the vowel after it; of several, the last (or a pair that sounds as one).
        while cut - 1 > a and letters[cut - 1] not in "aeiou" and b - cut < 1:
            cut -= 1
        if cut - 1 > a and letters[cut - 1 : cut + 1] in ("th", "sh", "ch", "ph", "wh", "qu"):
            cut -= 1
        cuts.append(at[cut])
    cuts.append(len(word))
    parts = [word[a:b] for a, b in pairwise(cuts)]
    return [(p + ("-" if i < len(parts) - 1 else ""), v) for i, (p, v) in enumerate(zip(parts, vowels))]


# ---- Where each letter is sung


@lru_cache(maxsize=1)
def aligner(path):
    from torchaudio.pipelines import MMS_FA

    model = MMS_FA.get_model(
        with_star=False, dl_kwargs={"model_dir": str(path.parent), "file_name": path.name}
    )
    return model.eval(), MMS_FA.get_dict(star=None)


def letters_heard(path, y):
    """How likely each letter is every 20 ms, half a minute at a time, with a second on either side for context."""
    import torch

    model, _ = aligner(path)
    size, extra, hop = 30 * HEARING, HEARING, 320
    rows = []
    for at in range(0, len(y), size):
        lo, hi = max(0, at - extra), min(len(y), at + size + extra)
        chunk = y[lo:hi]
        if len(chunk) < 800:
            break
        with torch.inference_mode():
            out = torch.log_softmax(model(torch.from_numpy(chunk.copy())[None])[0][0], -1)
        first = (at - lo) // hop
        rows.append(out[first : first + size // hop] if hi < len(y) else out[first:])
    return torch.cat(rows)


def align(path, y, words, sure=0.3):
    """
    `(word, seconds each of its letters starts, seconds it ends)` for the words really in the recording. A speech model
    makes up words for scat and noise: those the letters don't bear out are dropped, and the others are found again.
    """
    from torchaudio.functional import forced_align, merge_tokens

    heard = letters_heard(path, y)
    _, codes = aligner(path)
    words = [(w, [codes[c] for c in re.sub(r"[^a-z]", "", w.lower())]) for w in words]
    words = [(w, tokens) for w, tokens in words if tokens]
    while words:
        import torch

        targets = [t for _, tokens in words for t in tokens]
        repeats = sum(a == b for a, b in pairwise(targets))
        if len(targets) + repeats > len(heard):
            return []
        path_, scores = forced_align(heard[None], torch.tensor([targets]), blank=0)
        spans = merge_tokens(path_[0], scores[0].exp())
        found, i = [], 0
        for _, tokens in words:
            found.append(spans[i : i + len(tokens)])
            i += len(tokens)
        trust = np.array([np.mean([s.score for s in spans]) for spans in found])
        # One slurred word in a clear line is still sung. Four unlikely ones in a row are made up.
        keep = np.ones(len(trust), dtype=bool)
        doubted, count = ndimage.label(trust < sure)
        for run in range(1, count + 1):
            if (doubted == run).sum() >= min(4, len(trust)):
                keep[doubted == run] = False
        if keep.all():
            return [
                (w, [s.start * 0.02 for s in spans], spans[-1].end * 0.02)
                for (w, _), spans in zip(words, found)
            ]
        words = [w for w, k in zip(words, keep) if k]
    return []


# ---- Pitch


@lru_cache(maxsize=1)
def tracker():
    from swift_f0 import SwiftF0

    return SwiftF0()


def track(y):
    """Seconds, pitch (MIDI, fractional), certainty and loudness (dB below the loudest) of each frame."""
    r = tracker().detect(np.asarray(y, dtype=np.float32), HEARING, fmin=55, fmax=1000)
    pitch = 69 + 12 * np.log2(np.maximum(r.pitch_hz, 1) / 440)
    return r.timestamps, pitch, r.confidence, r.loudness_db - np.max(r.loudness_db)


def tuning(pitch, weight):
    """How far the singer's semitones lie from a piano's. People start on any pitch."""
    return float(np.angle(np.sum(weight * np.exp(2j * np.pi * pitch))) / (2 * np.pi))


def settle(pitch, weight, another):
    """
    The fewest steady pitches that explain a stretch of singing: `(first frame, end, pitch)` each. A slide costs little,
    since no frame costs more than a semitone and a half. A further note costs `another`, so it has to be held.
    """
    n = len(pitch)
    grid = np.arange(np.floor(pitch.min()), np.ceil(pitch.max()) + 0.1, 0.25)
    off = np.minimum(abs(pitch[:, None] - grid[None]), 1.5) * weight[:, None]
    total = np.vstack([np.zeros(len(grid)), np.cumsum(off, axis=0)])
    shortest = 5  # frames of 16 ms
    best, came = np.full(n + 1, np.inf), [None] * (n + 1)
    best[0] = -another
    for j in range(1, n + 1):
        for i in range(max(1, j - shortest + 1)):
            if not np.isfinite(best[i]):
                continue
            costs = total[j] - total[i]
            k = int(np.argmin(costs))
            if best[i] + costs[k] + another < best[j]:
                best[j], came[j] = best[i] + costs[k] + another, (i, float(grid[k]))
    found, j = [], n
    while j:
        i, value = came[j]
        found.append((i, j, value))
        j = i
    return found[::-1]


def held(pitch, weight, sung_in):
    """Settled notes, less those that are only the way into or between others."""
    if len(pitch) < 3:
        return [(0, len(pitch), float(np.median(pitch)))]
    # A second note on one syllable has to earn its place; between syllables nobody has said how many there are.
    runs = settle(pitch, weight, 9.0 if sung_in else 5.0)
    merged = [runs[0]]
    for i, j, value in runs[1:]:
        a, _, last = merged[-1]
        if abs(value - last) < 1.3:
            merged[-1] = (a, j, last if (i - a) >= (j - i) else value)
        else:
            merged.append((i, j, value))
    # The value a listener takes from a run is where it is steadiest.
    out = []
    for i, j, _ in merged:
        part, w = pitch[i:j], weight[i:j]
        speed = abs(np.gradient(part)) if len(part) > 2 else np.zeros(len(part))
        still = w * np.exp(-speed / 0.25) + 1e-6
        order = np.argsort(part)
        half = np.searchsorted(np.cumsum(still[order]), still.sum() / 2)
        out.append((i, j, float(part[order][min(half, len(part) - 1)])))
    return out


def attack(y):
    """How much new sound comes in at each time: seconds, and the rise over the bands an ear hears. A syllable shows in it that
    neither loudness nor pitch does: the da-ba-da on one held note."""
    f, t, power = signal.stft(y, HEARING, nperseg=512, noverlap=384)
    power = abs(power)
    edges = 700 * (10 ** (np.linspace(np.log10(1 + 100 / 700), np.log10(1 + 6500 / 700), 34)) - 1)
    bands = np.stack(
        [power[(f >= a) & (f <= max(b, a + 32))].mean(0) for a, b in zip(edges[:-2], edges[2:])]
    )
    bands = np.log10(bands + 0.02 * np.percentile(bands, 95) + 1e-9)
    bands = ndimage.gaussian_filter1d(bands, 1.2, axis=1)
    return t[3:] - 0.012, np.maximum(bands[:, 3:] - bands[:, :-3], 0).mean(0)


def pulse(t, rise):
    """The time between the even attacks people sing in, mostly eighths, and how surely there is one (0.2 is a steady one)."""
    if len(t) < 250:
        return 0.0, 0.0
    step = t[1] - t[0]
    x = np.maximum(rise - ndimage.uniform_filter1d(rise, round(0.5 / step)), 0)
    x = x - x.mean()
    size = 2 * len(x)
    alike = np.fft.irfft(abs(np.fft.rfft(x, size)) ** 2)[: len(x)]
    if alike[0] <= 0:
        return 0.0, 0.0
    alike = ndimage.gaussian_filter1d(alike / alike[0], 1.5)
    gaps, lags = np.arange(0.14, 0.62, 0.002), np.arange(len(alike)) * step
    # One after the next, and the one after that.
    score = sum(w * np.interp(k * gaps, lags, alike) for k, w in ((1, 1), (2, 0.6), (3, 0.3)))
    peaks, _ = signal.find_peaks(score)
    if not len(peaks):
        return 0.0, 0.0
    best = peaks[np.argmax(score[peaks])]
    return float(gaps[best]), float(max(0, score[best]))


def strikes(y):
    """When a new syllable starts, in seconds: the strongest attacks that are no closer than the pulse allows."""
    t, rise = attack(y)
    gap, _ = pulse(t, rise)
    apart = float(np.clip(0.42 * (gap or 0.25), 0.09, 0.16))
    peaks, _ = signal.find_peaks(rise, prominence=max(0.025, 0.25 * np.percentile(rise, 95)))
    kept = []
    for i in sorted(peaks, key=lambda i: -rise[i]):
        if all(abs(t[i] - u) > apart for u in kept):
            kept.append(float(t[i]))
    return np.sort(kept)


def listen(y, words, aligner_path):
    """The notes of a recording at 16 kHz. `words` is what a speech model heard in it, in order."""
    t, pitch, sure, loud = track(y)
    if len(t) < 5:
        return []
    # A pure tone (a whistle, a soft hum) leaves the tracker unsure, but it holds still as noise never does.
    still = ndimage.maximum_filter1d(abs(np.gradient(pitch)), 5) < 0.12
    voiced = ((sure > 0.5) | ((sure > 0.1) & still)) & (loud > -38)
    # A click or a knock has a pitch too, for a moment.
    voiced = ndimage.binary_opening(voiced, np.ones(3))
    if voiced.sum() < 5:
        return []
    weight = np.where(still, np.maximum(sure, 0.5), sure) * np.clip((loud + 45) / 30, 0.15, 1)
    placed = align(aligner_path, y, words) if words and aligner_path.is_file() else []

    # Every syllable: when its vowel starts, when the syllable starts, and its text.
    marks = []
    for word, letters, end in placed:
        for text, vowel in syllables(word):
            first = vowel
            while first > 0 and re.sub(r"[^a-z]", "", word.lower())[first - 1] not in VOWELS:
                first -= 1
            marks.append([letters[vowel], letters[first] if first else letters[0], text, end])
    # From one vowel straight into another, a syllable begins where the pitch moves: "re-al", "the edge".
    for a, b in pairwise(marks):
        if b[1] > b[0] - 0.03 and b[0] - a[0] < 0.6:
            lo, hi = np.searchsorted(t, [a[0] + 0.05, b[0] + 0.03])
            if hi - lo >= 5 and voiced[lo:hi].all():
                moves = abs(np.gradient(ndimage.gaussian_filter1d(pitch[lo:hi], 1.0)))
                if moves.max() > 0.35:
                    b[1] = float(t[lo + int(np.argmax(moves))])
                    b[0] = max(b[1], (b[0] + b[1]) / 2)

    # Stretches to find notes in: one for each syllable, and whatever is sung where there are none.
    stretches = []
    for k, (vowel, starts, text, end) in enumerate(marks):
        after = marks[k + 1] if k + 1 < len(marks) else None
        until = after[1] if after and after[1] > vowel + 0.04 else after[0] - 0.03 if after else np.inf
        lo, hi = np.searchsorted(t, [max(starts, vowel - 0.035), until])
        # A word is over at its last letter, or when the voice stops after it.
        ring = np.searchsorted(t, max(end, vowel + 0.1))
        quiet = np.flatnonzero(~voiced[ring:hi])
        stop = ring + quiet[0] if len(quiet) and ring < hi else hi
        stretches.append((lo, max(stop, lo + 1), vowel, text))
        if stop < hi:
            stretches.append((stop, hi, None, ""))
    if marks:
        stretches.append((0, np.searchsorted(t, marks[0][1]), None, ""))
    else:
        stretches.append((0, len(t), None, ""))

    drift = tuning(pitch[voiced], (weight * np.exp(-abs(np.gradient(pitch)) / 0.2))[voiced])
    struck_at = strikes(y)
    raw = []  # start, end, pitch as sung, word
    for lo, hi, vowel, text in stretches:
        at = np.flatnonzero(voiced[lo:hi]) + lo
        if vowel is not None and len(at) < 3:
            # Half whispered: what the tracker makes of it, if anything.
            at = np.flatnonzero((sure[lo:hi] > 0.2) & (loud[lo:hi] > -38)) + lo
            value = float(np.median(pitch[at])) if len(at) >= 2 else None
            raw.append((vowel, vowel + 0.12, value, text))
            continue
        if not len(at):
            continue
        cuts = np.flatnonzero(np.diff(at) > (9 if vowel is not None else 4)) + 1
        groups = np.split(at, cuts)
        if vowel is None:
            # Without words a syllable is what lies between two attacks. One right at the edge of the voice is that edge.
            groups = [
                part
                for g in groups
                for part in np.split(
                    g,
                    np.searchsorted(
                        t[g], [u for u in struck_at if t[g[0]] + 0.09 < u < t[g[-1]] - 0.07]
                    ),
                )
                if len(part) >= (5 if marks else 4)
            ]
        first = True
        for g in groups:
            for i, j, value in held(pitch[g], weight[g], True):
                start = vowel if first and vowel is not None else t[g[i]]
                end = t[g[j - 1]] + 0.016
                if first or end - start >= 0.07:
                    raw.append((start, max(end, start + 0.05), value, text if first else ""))
                first = False if vowel is not None else first
    raw.sort(key=lambda n: n[0])
    # A syllable with no pitch of its own is spoken on the way to the next.
    for i in range(len(raw) - 1, -1, -1):
        if raw[i][2] is None:
            near = [n[2] for n in [*raw[i + 1 : i + 2], *raw[max(0, i - 1) : i]] if n[2] is not None]
            raw[i] = (*raw[i][:2], near[0] if near else None, raw[i][3])
    raw = [n for n in raw if n[2] is not None]
    if not raw:
        return []

    long = np.array([min(n[1] - n[0], 0.6) for n in raw])
    values = np.array([n[2] - drift for n in raw])
    # Between two semitones, the one the rest of the song uses more.
    use = np.zeros(12)
    for v, w in zip(values, long):
        use[round(v) % 12] += w * (1 - 2 * abs(v - round(v)))
    use /= use.sum() or 1
    notes = []
    for (start, end, _, word), v in zip(raw, values):
        near = [int(np.floor(v)), int(np.floor(v)) + 1]
        alike = [
            u
            for (*_, w), u in zip(raw, values)
            if word and w.lower() == word.lower() and abs(u - v) < 1.2
        ]
        p = min(
            near,
            key=lambda p: (
                abs(v - p)
                - 0.6 * min(use[p % 12], 0.25)
                - (0.15 * np.mean([round(u) == p for u in alike]) if len(alike) > 1 else 0)
            ),
        )
        notes.append(Sung(float(start), float(end), int(np.clip(p, 24, 96)), word))
    for a, b in pairwise(notes):
        a.end = max(a.start + 0.02, min(a.end, b.start))
    return notes


def repeat(y_track, longest=16.0):
    """How many seconds until the line comes round again, and how surely (0 to 1): a singer repeats whole bars."""
    t, pitch, sure, _ = y_track
    step = 0.02
    grid = np.arange(0, t[-1], step)
    near = np.clip(np.searchsorted(t, grid), 0, len(t) - 1)
    p, on = pitch[near], sure[near] > 0.5
    best = (0.0, 0.0)
    for lag in range(round(1.4 / step), min(round(longest / step), int(len(grid) * 0.7))):
        a, b = on[lag:], on[:-lag]
        both, either = a & b, a | b
        if both.sum() < 40:
            continue
        like = np.exp(-abs(p[lag:][both] - p[:-lag][both]) / 1.0).sum() / either.sum()
        if like > best[1] * 1.03:
            best = (lag * step, float(like))
    return best
