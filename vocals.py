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

from notation import Note

RATE = 24000


def decode(data):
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
                "50",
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
            timeout=20,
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


def draft(y, bpm, reference=None):
    tick = 15 / bpm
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
        if start >= 16:
            continue
        stop = min(16, max(start + 1, round((t[group[-1]] + 0.035) / tick)))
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
