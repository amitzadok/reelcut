"""Beats of the music and waveform peaks (numpy only)."""
import numpy as np

from reelcut.audio import find_beats, peaks

SR = 22050


def click_track(bpm: float, seconds: float = 30, first: float = 0.25) -> tuple:
    t = np.arange(int(SR * seconds)) / SR
    x = 0.02 * np.sin(2 * np.pi * 110 * t)
    n = int(0.03 * SR)
    click = np.sin(2 * np.pi * 900 * np.arange(n) / SR) * np.hanning(n)
    times = np.arange(first, seconds - 0.1, 60 / bpm)
    for b in times:
        i = int(b * SR)
        x[i:i + n] += 0.8 * click
    return x.astype(np.float32), times


def test_tempo_and_beats_of_a_click_track():
    for bpm in (96, 120, 140):
        x, times = click_track(bpm)
        res = find_beats(x, SR)
        assert abs(res["bpm"] - bpm) < 1.0, (bpm, res["bpm"])
        beats = np.array(res["beats"])
        assert len(beats) >= len(times) - 3
        # every beat lands on a click (not between clicks, and without drifting along the track)
        off = np.abs(beats[:, None] - times[None, :]).min(axis=1)
        assert off.max() < 0.05, (bpm, off.max())


def test_no_pulse_no_beats():
    rng = np.random.default_rng(1)
    assert find_beats((0.2 * rng.standard_normal(SR * 12)).astype(np.float32), SR) == {"bpm": 0.0, "beats": []}
    assert find_beats(np.zeros(SR * 12, dtype=np.float32), SR) == {"bpm": 0.0, "beats": []}
    assert find_beats(np.zeros(100, dtype=np.float32), SR) == {"bpm": 0.0, "beats": []}


def test_peaks():
    x = np.zeros(SR, dtype=np.float32)
    x[SR // 2:] = 0.5
    p = peaks(x, SR, per_sec=50)
    assert len(p) == 50 and p[0] == 0 and p[-1] == 255
    assert peaks(np.zeros(3, dtype=np.float32), SR) == []
