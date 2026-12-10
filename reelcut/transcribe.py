"""Speech-to-text with word timestamps (faster-whisper).

Hebrew defaults to the ivrit.ai fine-tune, which is far more accurate on Hebrew
than stock Whisper. The model is downloaded from Hugging Face on first use.
"""
from __future__ import annotations

import wave
from pathlib import Path
from typing import Dict, List, Optional

import numpy as np

DEFAULT_MODELS = {
    "he": "ivrit-ai/whisper-large-v3-turbo-ct2",
}
FALLBACK_MODEL = "large-v3-turbo"

_cache: Dict[str, object] = {}


def _model(name: str):
    from faster_whisper import WhisperModel  # heavy import: keep lazy

    if name not in _cache:
        try:
            import ctranslate2

            device = "cuda" if ctranslate2.get_cuda_device_count() > 0 else "cpu"
        except Exception:
            device = "cpu"
        compute = "float16" if device == "cuda" else "int8"
        _cache[name] = WhisperModel(name, device=device, compute_type=compute)
    return _cache[name]


def model_ready(language: str = "he", model_name: Optional[str] = None) -> bool:
    """Is the speech model already on this computer? If not, the first transcription downloads it (about 1.6 GB),
    and only then does the page say that this step takes minutes longer. Looks in the cache only, never online."""
    name = model_name or DEFAULT_MODELS.get(language, FALLBACK_MODEL)
    if name in _cache or Path(name).is_dir():
        return True
    try:
        from faster_whisper.utils import download_model

        download_model(name, local_files_only=True)
    except Exception:  # noqa: BLE001 - not in the cache (or faster-whisper cannot say): it would be downloaded
        return False
    return True


def load_wav(path: Path) -> np.ndarray:
    """Read the 16 kHz mono 16-bit WAV that media.extract_audio writes, as float32 in [-1, 1].

    We decode it ourselves instead of letting faster-whisper use PyAV, whose newer
    releases broke faster-whisper's decode_audio (unexpected 'metadata_errors').
    """
    with wave.open(str(path), "rb") as w:
        if w.getsampwidth() != 2 or w.getnchannels() != 1 or w.getframerate() != 16000:
            raise ValueError(f"{path}: expected 16 kHz mono 16-bit WAV")
        frames = w.readframes(w.getnframes())
    return np.frombuffer(frames, dtype="<i2").astype(np.float32) / 32768.0


def transcribe(audio: Path, language: str = "he", model_name: Optional[str] = None) -> List[dict]:
    """Return segments: [{start, end, text, words: [{start, end, word}]}]."""
    name = model_name or DEFAULT_MODELS.get(language, FALLBACK_MODEL)
    model = _model(name)
    segments, _info = model.transcribe(
        load_wav(audio),
        language=language,
        word_timestamps=True,
        vad_filter=True,
        beam_size=5,
    )
    out = []
    for seg in segments:
        words = [
            {"start": round(w.start, 2), "end": round(w.end, 2), "word": w.word.strip()}
            for w in (seg.words or [])
            if w.word.strip()
        ]
        out.append({"start": round(seg.start, 2), "end": round(seg.end, 2), "text": seg.text.strip(), "words": words})
    return out
