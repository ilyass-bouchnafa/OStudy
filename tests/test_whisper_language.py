import pytest

pytest.importorskip("whisper")
from src.transcription.whisper_service import _resolve_language  # noqa: E402


def test_clear_detection_is_kept():
    assert _resolve_language({"ar": 0.9, "fr": 0.05}) == "ar"


def test_ambiguous_detection_prefers_french():
    assert _resolve_language({"ca": 0.45, "fr": 0.40, "es": 0.1}) == "fr"


def test_ambiguous_detection_without_preferred_language_keeps_top():
    assert _resolve_language({"ca": 0.45, "gl": 0.40}) == "ca"
