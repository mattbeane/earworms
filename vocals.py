"""Local, monophonic take analysis. A draft is never installed without confirmation."""

import re
import subprocess
from functools import lru_cache
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
import parselmouth as pm
from scipy import ndimage, signal
from scipy.io import wavfile

from notation import BAR, BARS_MAX, Note

RATE = 24000


def decode(data, seconds=600):
    with TemporaryDirectory() as tmp:
        f = Path(tmp) / "input.audio"
        f.write_bytes(data)
        proc = subprocess.run(
            [
                "ffmpeg",
                "-nostdin",
                "-v",
                "error",
                "-protocol_whitelist",
                "file,pipe",
                "-format_whitelist",
                "mov,mp3,wav,aiff,flac,matroska,webm,ogg,aac",
                "-i",
                str(f),
                "-t",
                str(seconds),
                "-ac",
                "1",
                "-ar",
                str(RATE),
                "-f",
                "f32le",
                "pipe:1",
            ],
            check=False,
            capture_output=True,
            timeout=120,
        )
        if proc.returncode or not proc.stdout:
            raise ValueError("Use a WAV, MP3, M4A or WebM recording.")
        y = np.frombuffer(proc.stdout, dtype="<f4")
        return signal.sosfilt(
            signal.butter(2, 42, fs=RATE, btype="highpass", output="sos"), np.nan_to_num(y)
        )


def save_wav(path, y):
    peak = np.max(abs(y))
    wavfile.write(path, RATE, np.int16(y * (0.87 * 32767 / max(peak, 0.002))))


@lru_cache(maxsize=1)
def speech_model(path):
    from pywhispercpp.model import Model

    return Model(
        str(path),
        language="en",
        n_threads=4,
        print_progress=False,
        print_realtime=False,
        context_params={"use_gpu": False},
    )


def recognize(path, y):
    if not path.is_file():
        return ""
    a = signal.resample_poly(y, 2, 3).astype(np.float32)
    a = a * 0.75 / max(0.01, np.max(abs(a)))
    segs = speech_model(path).transcribe(a, no_context=True)
    return " ".join(seg.text.strip() for seg in segs).strip()


def contour(y):
    if len(y) < RATE * 0.08 or np.max(abs(y)) < 0.002:
        return np.array([]), np.array([])
    p = pm.Sound(y, sampling_frequency=RATE).to_pitch_ac(
        time_step=0.005,
        pitch_floor=58,
        pitch_ceiling=1000,
        silence_threshold=0.065,
        voicing_threshold=0.48,
    )
    freq = p.selected_array["frequency"]
    t = p.xs()
    good = freq > 0
    return t[good], 69 + 12 * np.log2(freq[good] / 440)


def split_runs(t, pitch):
    """Ignore quick slides. Split sustained pitch changes and reattacked notes."""
    result = []
    for g in np.split(np.arange(len(t)), np.where(np.diff(t) > 0.044)[0] + 1):
        if len(g) < 10:
            continue
        y = ndimage.median_filter(pitch[g], size=9, mode="nearest")
        start = 0
        for j in range(15, len(g) - 12):
            if j - start < 15:
                continue
            prev = np.median(y[max(start, j - 18) : j])
            nxt = np.median(y[j : j + 13])
            if abs(nxt - prev) > 1.15 and abs(y[j] - nxt) < 0.52 and np.std(y[j : j + 13]) < 0.58:
                result.append(g[start:j])
                start = j
        result.append(g[start:])
    return result


def draft(y, bpm, reference=None, bars=1):
    tick = 15 / bpm
    total = BAR * bars
    t, pitch = contour(y)
    if len(t) < 12:
        return []
    if reference:
        notes = []
        for n in reference:
            # Vowels can start well after the nominal beat, particularly after sibilants.
            pts = pitch[(t >= n.start * tick - 0.015) & (t < (n.start + n.length) * tick)]
            if len(pts) >= 5:
                notes.append(
                    n.model_copy(update={"pitch": int(np.clip(round(float(np.median(pts))), 24, 96))})
                )
        return notes
    notes = []
    for group in split_runs(t, pitch):
        start = round(t[group[0]] / tick)
        if start >= total:
            continue
        stop = min(total, max(start + 1, round((t[group[-1]] + 0.035) / tick)))
        val = int(np.clip(round(np.median(pitch[group])), 24, 96))
        if notes and start <= notes[-1].start:
            continue
        if notes and start <= notes[-1].start + notes[-1].length:
            notes[-1].length = int(start - notes[-1].start)
        notes.append(Note(start=int(start), length=int(stop - start), pitch=val))
    return notes


def assign_words(notes, text):
    tokens = re.findall(r"[\w’']+", text)
    for i, n in enumerate(notes):
        n.word = (tokens[i] if i < len(tokens) else "")[:96]
    return len(notes) == len(tokens)


def sung(y):
    """The notes of a free recording, before any grid: onset and end in seconds, and pitch, in tune with the singer."""
    t, pitch = contour(y)
    if len(t) < 12:
        return []
    runs = [(t[g[0]], t[g[-1]] + 0.005, float(np.median(pitch[g]))) for g in split_runs(t, pitch)]
    if not runs:
        return []
    # People start on any pitch. Round to the singer's own semitones, not to a piano's.
    weights = np.array([end - start for start, end, _ in runs])
    turns = np.exp(2j * np.pi * np.array([p for *_, p in runs]))
    drift = float(np.angle(np.sum(weights * turns)) / (2 * np.pi))
    pitches = [round(p - drift) for *_, p in runs]
    # One note an octave or more from both its neighbors is the pitch tracker's slip, not a yodel.
    for i in range(1, len(pitches) - 1):
        before, after = pitches[i] - pitches[i - 1], pitches[i] - pitches[i + 1]
        if min(before, after) >= 11:
            pitches[i] -= 12
        elif max(before, after) <= -11:
            pitches[i] += 12
    return [(a, b, int(np.clip(p, 24, 96))) for (a, b, _), p in zip(runs, pitches)]


def find_tempo(onsets, lengths, around=None):
    """
    The steady beat that puts the most onsets on strong places: beats a minute and the time of one beat. A guess: a
    melody sung alone often fits half or double the tempo as well, so ordinary tempos win a tie. `around` is what the
    singer says it is. Judged a few seconds at a time, because nobody holds a tempo for a minute without a click.
    """
    onsets = np.asarray(onsets, dtype=float)
    weights = np.sqrt(np.clip(lengths, 0.02, 0.6))
    windows = [
        w
        for lo in np.arange(onsets[0], onsets[-1] + 0.01, 4)
        if (w := np.flatnonzero((onsets >= lo) & (onsets < lo + 8))).size >= 4
    ]
    if not windows:
        return float(around or 100), float(onsets[0])
    phases = np.arange(16) / 16
    if around:
        choices = np.arange(max(45, around * 0.96), min(200, around * 1.04) + 0.01, 0.25)
    else:
        choices = np.arange(60, 180.1, 0.5)

    def fits(w, bpm):
        turns = onsets[w][None, :] * bpm / 60 - phases[:, None]
        fit = sum(k * np.cos(2 * np.pi * n * turns) for n, k in [(1, 0.4), (2, 0.35), (4, 0.25)])
        return (fit @ weights[w]) / weights[w].sum()

    def score(bpm):
        usual = 1 if around else 0.6 + 0.4 * np.exp(-0.5 * (np.log2(bpm / 104) / 0.55) ** 2)
        return usual * np.mean([fits(w, bpm).max() for w in windows])

    bpm = max(choices, key=score)
    # Where offbeats fit as well as beats, the first note is on one.
    first = 0.05 * np.cos(2 * np.pi * (onsets[0] * bpm / 60 - phases))
    return float(bpm), float(phases[int(np.argmax(fits(windows[0], bpm) + first))] * 60 / bpm)


def on_grid(notes, bpm=None, pickup=0):
    """
    Free notes on a grid that follows the singer: `(bpm, downbeat, bars, notes)`, the downbeat in seconds of the
    recording (negative for one before it starts). With `pickup`, that many sixteenths come before the first full bar.
    """
    onsets, lengths = [a for a, *_ in notes], [b - a for a, b, _ in notes]
    bpm, beat_at = find_tempo(onsets, lengths, bpm)
    tick = first_tick = 15 / bpm
    # The beat the first note is on, or just after.
    downbeat = beat_at + np.floor((onsets[0] - beat_at) / (4 * tick) + 0.13) * 4 * tick
    if pickup:
        downbeat = onsets[0] - (BAR - pickup) * tick
    here, at = downbeat, 0  # the grid as the singer has it now: time `here` is sixteenth `at`
    placed = []
    for a, b, pitch in notes:
        steps = max(0, round((a - here) / tick))
        slip = a - (here + steps * tick)
        start = at + steps
        here, at = here + steps * tick + 0.3 * slip, start
        if steps:
            tick = float(np.clip(tick + 0.12 * slip / steps, first_tick * 0.9, first_tick * 1.1))
        stop = max(start + 1, start + round((b + 0.03 - a) / tick))
        if placed:
            last = placed[-1]
            if start <= last.start:
                start = last.start + 1
                stop = max(stop, start + 1)
            # A breath of a sixteenth is a consonant: sing through it.
            if start - (last.start + last.length) <= 1:
                last.length = start - last.start
        if start >= BAR * BARS_MAX:
            break
        placed.append(
            Note(start=int(start), length=int(min(stop, BAR * BARS_MAX) - start), pitch=pitch)
        )
    # The tempo they averaged keeps the recording and the notes together over the whole song.
    span = placed[-1].start - placed[0].start
    if span >= BAR:
        average = 15 * span / (onsets[len(placed) - 1] - onsets[0])
        if abs(average / bpm - 1) < 0.08:
            bpm = average
    bars = max(1, -(-max(n.start + n.length for n in placed) // BAR))
    return round(float(np.clip(bpm, 45, 200)), 1), float(downbeat), int(bars), placed


def from_downbeat(y, downbeat, seconds):
    """`seconds` of the recording from its downbeat, with silence where it has none."""
    first, count = round(downbeat * RATE), round(seconds * RATE)
    y = np.pad(y, (max(0, -first), 0))[max(0, first) :][:count]
    return np.pad(y, (0, count - len(y)))


def timed_words(path, y):
    """Words with the second each starts, or none without a speech model."""
    if not path.is_file():
        return []
    a = signal.resample_poly(y, 2, 3).astype(np.float32)
    a = a * 0.75 / max(0.01, np.max(abs(a)))
    segs = speech_model(path).transcribe(
        a, no_context=True, token_timestamps=True, max_len=1, split_on_word=True
    )
    words = [(seg.t0 / 100, seg.text.strip()) for seg in segs]
    # "[Music]", "(humming)": what it says when it hears no words.
    return [(t, w) for t, w in words if w and not re.match(r"[\[(♪*]", w) and re.search(r"\w", w)]


def place_words(notes, words, bpm, downbeat):
    """Each word on the nearest note that has none, in order."""
    tick = 15 / bpm
    free = 0
    for t, word in words:
        if free >= len(notes):
            break
        i = min(range(free, len(notes)), key=lambda k: abs(downbeat + notes[k].start * tick - t))
        if abs(downbeat + notes[i].start * tick - t) > 0.9:
            continue
        notes[i].word = word.strip('.,!?;:"')[:96]
        free = i + 1
