"""Audio analysis with numpy only: waveform peaks for the timeline, beats of the music track, and how
loud the speech and the background noise of a clip are (for the voice clean-up)."""
from __future__ import annotations

import json
import math
import subprocess
import wave
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import numpy as np

from . import media
from .plan import write_text_atomic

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


# ----------------------------------------------------------------------------- voice
# The voice clean-up needs two numbers per clip: how loud its speech is, and how loud the steady
# noise under it. Both are measured once per file, from the original sound, in 50 ms blocks.
VOICE_BLOCK = 0.05   # seconds
VOICE_RANGE = 12.0   # dB: the most a clip is raised or lowered to match the others
VOICE_SR = 48000


def block_powers(src: Path, block: float = VOICE_BLOCK) -> np.ndarray:
    """Mean power (1.0 = full scale) of every `block` seconds of a file's sound, read as it is decoded."""
    n = int(VOICE_SR * block)
    proc = subprocess.Popen(["ffmpeg", "-v", "error", "-i", str(src), "-vn", "-ac", "1", "-ar", str(VOICE_SR), "-f", "s16le", "-"],
                            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    out = []
    while True:
        chunk = proc.stdout.read(n * 2 * 400)  # 20 seconds at a time, whatever the length of the file
        if not chunk:
            break
        x = np.frombuffer(chunk[: len(chunk) // (2 * n) * (2 * n)], dtype="<i2").astype(np.float32) / 32768.0
        if len(x):
            out.append((x.reshape(-1, n) ** 2).mean(axis=1))
    proc.wait()
    return np.concatenate(out) if out else np.zeros(0, dtype=np.float32)


def voice_of(powers: np.ndarray, words: List[Tuple[float, float]], block: float = VOICE_BLOCK) -> Optional[dict]:
    """{"speech", "noise"} in dB under full scale and "spoken" seconds, from a clip's block powers and
    the times of its words. None when less than half a second of speech is heard.
    speech: the louder half of the blocks inside words (word times are rough, and a block of breath
    between syllables is not the voice). noise: the quiet tenth of the whole clip, which is what is
    heard between sentences; never taken to be closer than 10 dB to the speech."""
    said = np.zeros(len(powers), dtype=bool)
    for a, b in words:
        said[max(0, int(a / block)): max(0, int(math.ceil(b / block)))] = True
    loud = np.sort(powers[said & (powers > 0)])
    if len(loud) * block < 0.5:
        return None
    speech = 10 * math.log10(float(loud[len(loud) // 2:].mean()))
    noise = min(10 * math.log10(float(np.percentile(powers[powers > 0], 10))), speech - 10)
    return {"speech": round(speech, 1), "noise": round(noise, 1), "spoken": round(len(loud) * block, 1)}


def voice_levels(work: Path, clips: dict, measure: bool = True) -> Optional[Dict[str, dict]]:
    """{clip id: {"speech", "noise", "spoken"}} for every clip of the index in which speech is heard.
    Measured once per file and kept in <project>/work/voice.json. measure=False: only what is
    already known, or None when a clip is still to be measured."""
    cache = work / "voice.json"
    try:
        known = json.loads(cache.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        known = {}
    out, changed = {}, False
    for cid, c in clips.items():
        words = [(float(w["start"]), float(w["end"])) for s in c.get("transcript") or [] for w in s.get("words") or []]
        if not words or not c.get("has_audio"):
            continue
        src = Path(c["path"])
        try:
            stamp = f"{src.stat().st_size}:{int(src.stat().st_mtime)}:{len(words)}"
        except OSError:
            continue
        got = known.get(cid)
        if not got or got.get("stamp") != stamp:
            if not measure:
                return None
            got = {"stamp": stamp, **(voice_of(block_powers(src), words) or {})}
            known[cid], changed = got, True
        if "speech" in got:
            out[cid] = {k: got[k] for k in ("speech", "noise", "spoken")}
    if changed:
        work.mkdir(parents=True, exist_ok=True)
        write_text_atomic(cache, json.dumps(known))  # the editor reads it while a render may be measuring
    return out


def voice_gains(levels: Dict[str, dict]) -> Dict[str, float]:
    """{clip id: dB} that brings the speech of every clip to one level: that of the clip in the
    middle, counting every clip by the seconds spoken in it, so the footage that does most of the
    talking stays as it is and the rest comes to it. Never more than VOICE_RANGE either way."""
    if not levels:
        return {}
    order = sorted(levels.values(), key=lambda v: -v["speech"])  # from the loudest: of two that talk as long, the quiet one comes up
    half, acc, ref = sum(v["spoken"] for v in order) / 2, 0.0, order[-1]["speech"]
    for v in order:
        acc += v["spoken"]
        if acc >= half - 1e-9:
            ref = v["speech"]
            break
    return {cid: round(max(-VOICE_RANGE, min(VOICE_RANGE, ref - v["speech"])), 1) for cid, v in levels.items()}
