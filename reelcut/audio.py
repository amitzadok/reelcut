"""Audio analysis with numpy only: waveform peaks for the timeline, and beats of the music track."""
from __future__ import annotations

import json
import wave
from pathlib import Path
from typing import List

import numpy as np

from . import media

PEAKS_PER_SEC = 50


def _read_wav(path: Path) -> tuple:
    with wave.open(str(path), "rb") as w:
        sr = w.getframerate()
        data = np.frombuffer(w.readframes(w.getnframes()), dtype="<i2").astype(np.float32) / 32768.0
        if w.getnchannels() > 1:
            data = data.reshape(-1, w.getnchannels()).mean(axis=1)
    return data, sr


def _to_wav(src: Path, dst: Path, sr: int, max_seconds: float = 0) -> None:
    cmd = ["ffmpeg", "-y", "-v", "error", "-i", str(src), "-vn", "-ac", "1", "-ar", str(sr)]
    if max_seconds:
        cmd += ["-t", f"{max_seconds:.1f}"]
    media.run(cmd + ["-c:a", "pcm_s16le", str(dst)])


def peaks(samples: np.ndarray, sr: int, per_sec: int = PEAKS_PER_SEC) -> List[int]:
    """Loudest sample of every 1/per_sec second, as 0-255."""
    hop = max(1, sr // per_sec)
    n = len(samples) // hop
    if n == 0:
        return []
    p = np.abs(samples[: n * hop]).reshape(n, hop).max(axis=1)
    top = float(np.percentile(p, 99.5)) or 1.0
    return [int(v) for v in np.clip(p / top, 0, 1) * 255]


def clip_peaks(work: Path, cid: str, src: Path) -> dict:
    """Waveform of a source clip; cached in <project>/work/peaks_<cid>.json."""
    cache = work / f"peaks_{cid}.json"
    if cache.exists():
        return json.loads(cache.read_text(encoding="utf-8"))
    wav = work / f"{cid}.wav"  # written by the analysis step
    if not wav.exists():
        work.mkdir(parents=True, exist_ok=True)
        _to_wav(src, wav, 16000)
    samples, sr = _read_wav(wav)
    out = {"per_sec": PEAKS_PER_SEC, "peaks": peaks(samples, sr)}
    cache.write_text(json.dumps(out), encoding="utf-8")
    return out


# ----------------------------------------------------------------------------- beats
def onset_envelope(samples: np.ndarray, sr: int, n_fft: int = 1024, hop: int = 512) -> np.ndarray:
    """How much new energy arrives in every frame (spectral flux), with the slow level removed."""
    if len(samples) < n_fft * 4:
        return np.zeros(0)
    n = 1 + (len(samples) - n_fft) // hop
    idx = np.arange(n_fft)[None, :] + hop * np.arange(n)[:, None]
    mag = np.abs(np.fft.rfft(samples[idx] * np.hanning(n_fft), axis=1))
    logmag = np.log1p(1000.0 * mag)
    flux = np.maximum(0.0, np.diff(logmag, axis=0)).sum(axis=1)
    win = max(3, int(0.5 * sr / hop))
    local = np.convolve(flux, np.ones(win) / win, mode="same")
    env = np.maximum(0.0, flux - local)
    return env / (env.max() or 1.0)


def find_beats(samples: np.ndarray, sr: int) -> dict:
    """Tempo and beat times of steady-tempo music. {"bpm": 0, "beats": []} when no clear pulse."""
    hop = 512
    env = onset_envelope(samples, sr, hop=hop)
    fps = sr / hop
    if len(env) < fps * 4:
        return {"bpm": 0.0, "beats": []}
    # tempo: the lag (60-180 BPM) where the envelope best matches a shifted copy of itself,
    # with a mild preference for ~120 BPM so we do not pick half or double time
    e = env - env.mean()
    ac = np.correlate(e, e, mode="full")[len(e) - 1 :]
    lags = np.arange(int(fps * 60 / 180), int(fps * 60 / 60) + 1)
    lags = lags[lags < len(ac)]
    if not len(lags) or ac[0] <= 0:
        return {"bpm": 0.0, "beats": []}
    bpm_of = 60.0 * fps / lags
    prior = np.exp(-0.5 * (np.log2(bpm_of / 120.0) / 0.9) ** 2)
    score = ac[lags] / ac[0] * prior
    best = int(lags[int(np.argmax(score))])
    if ac[best] / ac[0] < 0.05:
        return {"bpm": 0.0, "beats": []}
    # Refine period and phase together: slide a comb of beats over the (slightly blurred) envelope
    # and keep the spacing and offset that collect the most onset energy. A small error in the
    # period would drift by a whole beat over a minute, so the period is searched finely.
    blur = np.convolve(env, [0.25, 0.5, 0.25], mode="same")
    grid = np.arange(len(blur))

    def comb(center: float) -> tuple:
        top, period, off = -1.0, float(center), 0.0
        for per in np.linspace(center * 0.97, center * 1.03, 61):
            offsets = np.arange(0, per, 0.5)
            n_beats = int((len(blur) - 1 - per) // per)
            if n_beats < 4:
                continue
            pos = offsets[:, None] + per * np.arange(n_beats)[None, :]
            e_sum = np.interp(pos.ravel(), grid, blur).reshape(pos.shape).sum(axis=1) / n_beats
            k = int(np.argmax(e_sum))
            if e_sum[k] > top:
                top, period, off = float(e_sum[k]), float(per), float(offsets[k])
        return top, period, off

    best_e, period, off = comb(best)
    # Half time looks just as regular as the real tempo (every second beat still lands on a beat),
    # and whole-frame lags favour it. If beats twice as often carry about as much energy, the
    # faster tempo is the real one.
    if 60.0 * fps / (best / 2) <= 180.0:
        e2, p2, o2 = comb(best / 2)
        if e2 >= 0.8 * best_e:
            best_e, period, off = e2, p2, o2
    # a real pulse puts far more onset energy on the beats than off them
    if best_e < 3.0 * float(blur.mean() or 1.0):
        return {"bpm": 0.0, "beats": []}
    # envelope frame i compares windows i and i+1; the new energy sits around the middle of window i+1
    beats = np.arange(off, len(env) - 1, period) / fps + (hop + 1024 / 2) / sr
    return {"bpm": round(60.0 * fps / period, 1), "beats": [round(float(t), 3) for t in beats]}


def music_analysis(music: Path, work: Path) -> dict:
    """Waveform + beats of the music file; cached next to the project's work files."""
    cache = work / "music_analysis.json"
    stamp = f"{music.name}:{music.stat().st_size}:{int(music.stat().st_mtime)}"
    if cache.exists():
        data = json.loads(cache.read_text(encoding="utf-8"))
        if data.get("stamp") == stamp:
            return data
    work.mkdir(parents=True, exist_ok=True)
    wav = work / "music.wav"
    _to_wav(music, wav, 22050, max_seconds=240)
    samples, sr = _read_wav(wav)
    out = {"stamp": stamp, "duration": round(len(samples) / sr, 2), "per_sec": PEAKS_PER_SEC,
           "peaks": peaks(samples, sr), **find_beats(samples, sr)}
    cache.write_text(json.dumps(out), encoding="utf-8")
    wav.unlink(missing_ok=True)
    return out
