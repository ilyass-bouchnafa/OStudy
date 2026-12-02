import pytest

pytest.importorskip("whisper")
from src.transcription.whisper_service import _resolve_language  # noqa: E402


def test_clear_detection_is_kept():
    assert _resolve_language({"ar": 0.9, "fr": 0.05}) == "ar"


def test_ambiguous_detection_prefers_french():
    assert _resolve_language({"ca": 0.45, "fr": 0.40, "es": 0.1}) == "fr"


def test_ambiguous_detection_without_preferred_language_keeps_top():
    assert _resolve_language({"ca": 0.45, "gl": 0.40}) == "ca"


def test_audio_goes_through_a_unique_temporary_file_that_is_removed(monkeypatch):
    import os
    from types import SimpleNamespace

    from src.transcription import whisper_service

    seen = []

    class FakeMel:
        def to(self, device):
            return self

    class FakeModel:
        dims = SimpleNamespace(n_mels=80)
        device = "cpu"

        def detect_language(self, mel):
            return None, {"fr": 0.9, "en": 0.1}

        def transcribe(self, path, language, fp16):
            with open(path, "rb") as f:
                assert f.read() == b"audio-bytes"
            seen.append(path)
            return {"text": " bonjour "}

    monkeypatch.setattr(whisper_service, "get_whisper_model", FakeModel)
    monkeypatch.setattr(whisper_service.whisper, "load_audio", lambda path: path)
    monkeypatch.setattr(whisper_service.whisper, "pad_or_trim", lambda audio: audio)
    monkeypatch.setattr(whisper_service.whisper, "log_mel_spectrogram", lambda audio, n_mels: FakeMel())

    first = whisper_service.transcribe_audio(b"audio-bytes")
    whisper_service.transcribe_audio(b"audio-bytes")

    assert first == {"text": "bonjour", "language": "fr", "language_probability": 0.9}
    assert seen[0] != seen[1] and seen[0].endswith(".webm")
    assert not any(os.path.exists(path) for path in seen)
