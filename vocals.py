"""Local, monophonic take analysis. A draft is never installed without confirmation."""

import re
import subprocess
from functools import lru_cache
from itertools import pairwise
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
import parselmouth as pm
from scipy import signal
from scipy.io import wavfile

from listen import attack, listen, pulse, repeat, track
from notation import BAR, BARS_MAX, Note

RATE = 24000
NO_ALIGNER = Path("/nonexistent")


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
        context_params={"use_gpu": True},
    )


def recognize(path, y):
    if not path.is_file():
        return ""
    segs = speech_model(path).transcribe(for_models(y), no_context=True)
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


def draft(y, bpm, reference=None, bars=1, text="", aligner=NO_ALIGNER):
    """The notes of a take sung over the loop, at its tempo. With a `reference`, its rhythm and words at the pitches sung."""
    tick = 15 / bpm
    total = round(BAR * bars)
    if reference:
        t, pitch = contour(y)
        notes = []
        for n in reference:
            # Vowels can start well after the nominal beat, particularly after sibilants.
            pts = pitch[(t >= n.start * tick - 0.015) & (t < (n.start + n.length) * tick)]
            if len(pts) >= 5:
                notes.append(
                    n.model_copy(update={"pitch": int(np.clip(round(float(np.median(pts))), 24, 96))})
                )
        return notes
    found = sung(y, text, aligner)
    if not found:
        return []
    # The rhythm by itself first, then where in the loop it lies.
    onsets = np.array([n.start for n in found])
    at = fit_grid(onsets, bpm, twins=find_twins(found))[1]
    at = at + max(-int(at[0]), round(float(np.median(onsets / tick - at))))
    return write_down(found, at, tick, total)


def spoken(text):
    """The words of what a speech model wrote, without its remarks: "[Music]", "*singing*", "(humming)"."""
    text = re.sub(r"\[[^]]*\]|\([^)]*\)|\*[^*]*\*|[♪♫]", " ", text)
    return re.findall(r"[^\W\d_]+(?:['’][^\W\d_]+)*", text)


def for_models(y):
    a = signal.resample_poly(y, 2, 3).astype(np.float32)
    return a * 0.75 / max(0.01, np.max(abs(a)))


def sung(y, text="", aligner=NO_ALIGNER):
    """The notes of a recording before any grid, one for each syllable of `text` where it is heard."""
    if len(y) < RATE * 0.08 or np.max(abs(y)) < 0.002:
        return []
    return listen(for_models(y), spoken(text), aligner)


def comes_round(y):
    """After how many seconds the tune comes round again, and how surely."""
    return repeat(track(for_models(y))) if len(y) > RATE else (0.0, 0.0)


def evenly(y):
    """The time between the attacks a recording is sung in, and how even they are."""
    return pulse(*attack(for_models(y)))


def fit_grid(onsets, bpm, slack=0.035, twins=None, width=16):
    """
    The sixteenths a singer meant, at about this tempo, and how badly they fit. Follows the singer's clock, which leans
    a little either way, with several readings at once: which one is right often shows a few notes later. Beats are
    likelier than the sixteenths around them, and a line sung again (`twins`: a note's index to the one it repeats) is
    likelier in the same place in its bar. Answers `(cost of a note, sixteenth of each onset)`, the first counted
    from the beat it is on or after.
    """
    twins = twins or {}
    first_tick = 15 / bpm
    odd = [0.0, 0.8, 0.2, 0.8]
    # Each reading: its cost, the clock's time at the last note, the time a sixteenth takes, and the notes' places.
    readings = [
        (odd[place] + 0.3 * (place > 0), float(onsets[0]), first_tick, (place,)) for place in range(4)
    ]
    for i in range(1, len(onsets)):
        room = slack**2 * (1 + float(onsets[i] - onsets[i - 1]))
        best = {}
        for cost, here, tick, places in readings:
            middle = (onsets[i] - here) / tick
            for steps in {max(1, int(middle)), max(1, int(middle) + 1)}:
                slip = float(onsets[i] - here - steps * tick)
                at = places[-1] + steps
                total = cost + min(slip**2 / room, 9) + odd[at % 4]
                if i in twins and (at - places[twins[i]]) % BAR:
                    total += 0.7
                lean = min(max(tick + 0.08 * slip / steps, first_tick * 0.94), first_tick * 1.06)
                if at not in best or total < best[at][0]:
                    best[at] = (total, here + steps * tick + 0.3 * slip, lean, (*places, at))
        readings = sorted(best.values(), key=lambda r: r[0])[:width]
    cost, *_, places = readings[0]
    return cost / len(onsets), np.array(places)


def fit_pulse(onsets, bpm, width=80):
    """
    The same for scat, which has no words to say where a line goes but runs in even eighths: each attack is measured from
    the one before it, and after a breath the next phrase comes in on the beat, wherever the clock has got to.
    """
    tick = 15 / bpm

    def odd(place):
        return 1.0 * (place % 2) + 0.15 * (place % 4 > 0)

    # Each reading: its cost, when its first sixteenth was, where the singer's own clock is, and the notes' places.
    readings = [
        (odd(place) + 0.3 * (place > 0), float(onsets[0]) - place * tick, float(onsets[0]), (place,))
        for place in range(4)
    ]
    for before, now in pairwise(onsets):
        breath = min(max(0.0, (now - before) / tick - 3.4), 4)
        slack = 0.5 * (1 + 0.35 * breath)
        best = {}
        for cost, zero, here, places in readings:
            middle = (now - here) / tick
            for steps in range(max(1, int(np.floor(middle - 1))), max(1, int(np.ceil(middle + 1))) + 1):
                at, slip = places[-1] + steps, middle - steps
                # Not so far from the recording that the two can't be followed together.
                away = (now - zero - at * tick) / 0.5
                total = cost + min((slip / slack) ** 2, 9) + odd(at) + away**2
                if at not in best or total < best[at][0]:
                    best[at] = (total, zero, float(now - 0.3 * slip * tick), (*places, at))
        readings = sorted(best.values(), key=lambda r: r[0])[:width]
    cost, *_, places = readings[0]
    return cost / len(onsets), np.array(places)


def pulse_tempo(onsets, gap):
    """Beats a minute of someone whose attacks come every `gap` seconds: that is an eighth, or a quarter if they are slow."""
    middle = min((30 / gap, 60 / gap, 15 / gap), key=lambda bpm: abs(np.log2(bpm / 100)))
    choices = [bpm for bpm in np.arange(middle * 0.97, middle * 1.03, 0.5) if 45 <= bpm <= 200]
    return float(
        min(choices, key=lambda b: fit_pulse(onsets, b)[0] + 0.05 * abs(np.log(b / middle)) / 0.03)
    )


def find_twins(notes, least=4):
    """The notes that repeat an earlier line, by its words: each one's index to that of the one it repeats."""
    words = [re.sub(r"[^a-z]", "", n.word.lower()) for n in notes]
    sung = [i for i, w in enumerate(words) if w]
    twins = {}
    for b in range(1, len(sung)):
        if sung[b] in twins:
            continue
        best = []
        for a in range(b):
            run = 0
            while b + run < len(sung) and a + run < b and words[sung[a + run]] == words[sung[b + run]]:
                run += 1
            if run >= least and run > len(best):
                best = [(sung[b + k], sung[a + k]) for k in range(run)]
        twins.update(best)
    return twins


def find_tempo(onsets, around=None, twins=None, again=(0.0, 0.0), beat=(0.0, 0.0)):
    """
    Beats a minute. Any rhythm fits a fast enough grid, so ordinary tempos win a tie, and a line that comes round
    again does it after whole bars: by its words (`twins`), or else by its tune (`again`: after how many seconds, how
    surely). `beat` is the time between the attacks that come evenly, and how surely: a song without words has little else.
    `around` is what the singer says.
    """
    onsets = np.asarray(onsets, dtype=float)
    if len(onsets) < 4:
        return float(around or 100)
    if around:
        choices = np.arange(max(45, around * 0.96), min(200, around * 1.04) + 0.01, 0.5)
    else:
        choices = np.arange(60, 170.1, 1)
    if twins:
        lags, sure = np.array([onsets[b] - onsets[a] for b, a in twins.items()]), 1.0
    else:
        lags, sure = np.array([again[0]]), min(0.5, 2 * again[1])

    gap, steady = beat
    # The tune coming round tells whole bars only of someone who doesn't stop to breathe: the pulse knows better.
    if steady > 0.15 and not twins:
        sure *= 0.3

    def off(bpm):
        """How far the pulse is from the eighths, quarters or sixteenths of a tempo: 1 is another tempo."""
        if not gap or around:
            return 0
        return min(
            min((np.log(gap * bpm / 15 / n) / 0.025) ** 2, 1) + w
            for n, w in ((2, 0), (4, 0.25), (1, 0.4))
        )

    def cost(bpm):
        usual = 0 if around else 0.8 * (np.log2(bpm / 100) / 0.5) ** 2
        bars = lags * bpm / 240
        # Off by a sixteenth or two is a singer. Off by a beat is another tempo.
        whole = np.mean(np.minimum((16 * (bars - np.round(bars)) / 2) ** 2, 4)) / 4
        # Tight against the clock at any tempo: a wrong grid is no better for being finer.
        return (
            fit_grid(onsets, bpm, 0.035 * np.sqrt(100 / bpm), twins)[0]
            + usual
            + sure * whole
            + 5 * min(steady, 0.3) * off(bpm)
        )

    return float(min(choices, key=cost))


def write_down(notes, at, tick, total):
    """Notes at their sixteenths, as long as they were sung, one at a time."""
    placed = []
    for n, start in zip(notes, at):
        if start >= total:
            break
        if placed:
            last = placed[-1]
            gap = start - (last.start + last.length)
            # A breath of a sixteenth is a consonant: sing through it.
            if gap <= 1:
                last.length = int(start - last.start)
        length = max(1, round((n.end - n.start + 0.03) / tick))
        placed.append(
            Note(
                start=int(start),
                length=int(min(length, total - start)),
                pitch=n.pitch,
                word=n.word[:96],
            )
        )
    return placed


def on_grid(notes, bpm=None, pickup=0, again=(0.0, 0.0), beat=(0.0, 0.0)):
    """
    Free notes on a grid that follows the singer: `(bpm, downbeat, bars, notes)`, the downbeat in seconds of the
    recording (negative for one before it starts). With `pickup`, that many sixteenths come before the first full bar.
    """
    onsets = np.array([n.start for n in notes])
    twins = find_twins(notes)
    scat = len(onsets) >= 8 and np.mean([bool(n.word) for n in notes]) < 0.1 and beat[1] > 0.15
    if scat:
        bpm = bpm or pulse_tempo(onsets, beat[0])
        at = fit_pulse(onsets, bpm)[1]
    else:
        bpm = find_tempo(onsets, bpm, twins, again, beat)
        at = fit_grid(onsets, bpm, twins=twins)[1]
    if pickup:
        at = at - at[0] + BAR - pickup
    # The tempo they averaged keeps the recording and the notes together over the whole song.
    if at[-1] - at[0] >= BAR:
        slope, _ = np.polyfit(at, onsets, 1)
        if abs(15 / slope / bpm - 1) < 0.1:
            bpm = round(15 / slope, 1)
    bpm = float(np.clip(bpm, 45, 200))
    tick = 15 / bpm
    downbeat = float(np.median(onsets - at * tick))
    placed = write_down(notes, at, tick, BAR * BARS_MAX)
    bars = max(1, -(-max(n.start + n.length for n in placed) // BAR))
    return round(bpm, 1), downbeat, int(bars), placed


def from_downbeat(y, downbeat, seconds):
    """`seconds` of the recording from its downbeat, with silence where it has none."""
    first, count = round(downbeat * RATE), round(seconds * RATE)
    y = np.pad(y, (max(0, -first), 0))[max(0, first) :][:count]
    return np.pad(y, (0, count - len(y)))
