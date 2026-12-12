"""
src/transcription/whisper_service.py

Transcription of the microphone with Whisper: the model is loaded once (loading
it at each request costs CPU and RAM for nothing), and the language is detected
rather than imposed, since the courses and the questions are multilingual.

Language detection
------------------
Whisper detects the language (`model.detect_language`) from the first 30
seconds of audio, with a probability per language. The language is NOT forced,
except in this ambiguous case:

    If the two most likely languages are close (gap < AMBIGUITY_MARGIN) AND one
    of them is FR or EN, FR/EN is preferred to an unlikely language.

Why this bias?
--------------
On short clips, Whisper often confuses languages that sound alike (a 3-second
question can be classified "ca" Catalan or "gl" Galician instead of "fr",
because of an accent or background noise). The courses are mostly in French and
English: the bias strongly reduces these errors when the detection hesitates,
and other languages (Arabic, Spanish...) are still detected when the signal is
clear enough.
"""

import logging
import os
import tempfile
import threading

import whisper

logger = logging.getLogger(__name__)

# Model loaded only once (singleton), like the reranker.
_model = None
_lock = threading.Lock()

# Probability gap under which the detection is considered "ambiguous"
AMBIGUITY_MARGIN = 0.15

# Preferred languages in case of ambiguity, in order of preference
PREFERRED_LANGUAGES = ["fr", "en"]


def get_whisper_model(model_name: str = "base"):
    """Loads the Whisper model only once and keeps it in memory."""
    global _model
    if _model is None:
        with _lock:
            if _model is None:
                logger.info(f"whisper: loading the model '{model_name}'...")
                _model = whisper.load_model(model_name)
    return _model


def _resolve_language(probs: dict) -> str:
    """
    Decides the final language from Whisper's detection probabilities, with the
    FR/EN bias documented above.
    """
    ranked = sorted(probs.items(), key=lambda kv: kv[1], reverse=True)
    top_lang, top_prob = ranked[0]

    if len(ranked) < 2:
        return top_lang

    second_lang, second_prob = ranked[1]
    is_ambiguous = (top_prob - second_prob) < AMBIGUITY_MARGIN

    if not is_ambiguous:
        return top_lang  # clear detection, nothing is changed

    # Ambiguous: if a preferred language is among the plausible candidates, it is
    # chosen rather than the uncertain first place.
    candidates = {lang: p for lang, p in ranked if (top_prob - p) < AMBIGUITY_MARGIN}
    for preferred in PREFERRED_LANGUAGES:
        if preferred in candidates:
            return preferred

    return top_lang


def transcribe_audio(file_bytes: bytes, suffix: str = ".webm") -> dict:
    """
    Transcribes an audio file, detecting the language automatically (with the FR/EN
    bias in case of ambiguity, see _resolve_language).

    Returns
    -------
    dict: {"text": str, "language": str, "language_probability": float}
    """
    model = get_whisper_model()

    # Random name created atomically: a timestamp in ms could be the same for two
    # simultaneous requests. delete=False because Windows does not let ffmpeg open a
    # file that is still open.
    with tempfile.NamedTemporaryFile(prefix="audio_", suffix=suffix, delete=False) as f:
        f.write(file_bytes)
        tmp_path = f.name

    try:
        audio = whisper.load_audio(tmp_path)
        audio = whisper.pad_or_trim(audio)
        mel = whisper.log_mel_spectrogram(audio, n_mels=model.dims.n_mels).to(model.device)

        _, probs = model.detect_language(mel)
        language = _resolve_language(probs)

        result = model.transcribe(tmp_path, language=language, fp16=False)

        return {
            "text": result["text"].strip(),
            "language": language,
            "language_probability": round(float(probs.get(language, 0.0)), 3),
        }
    finally:
        if os.path.exists(tmp_path):
            os.remove(tmp_path)