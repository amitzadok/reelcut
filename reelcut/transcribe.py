"""Speech-to-text with word timestamps (faster-whisper).

Hebrew defaults to the ivrit.ai fine-tune, which is far more accurate on Hebrew
than stock Whisper. The model is downloaded from Hugging Face on first use.
"""
from __future__ import annotations

from pathlib import Path
from typing import Dict, List, Optional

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


def transcribe(audio: Path, language: str = "he", model_name: Optional[str] = None) -> List[dict]:
    """Return segments: [{start, end, text, words: [{start, end, word}]}]."""
    name = model_name or DEFAULT_MODELS.get(language, FALLBACK_MODEL)
    model = _model(name)
    segments, _info = model.transcribe(
        str(audio),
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
