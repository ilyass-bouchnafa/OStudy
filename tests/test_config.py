"""Settings: defaults, validation at startup and readable errors."""

import pytest

from src.config import ConfigError, Settings, load_settings


def _load(monkeypatch, **env):
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    return load_settings(_env_file=None)


def test_defaults_are_the_measured_configuration(monkeypatch):
    for name in ("TOP_K_RETRIEVAL", "TOP_K_RERANKED", "RERANK_MARGIN", "REFUSAL_THRESHOLD", "LLM_MODEL",
                 "USE_DECOMPOSITION", "USE_MULTI_QUERY", "QDRANT_COLLECTION", "EMBEDDING_MODEL"):
        monkeypatch.delenv(name, raising=False)
    settings = Settings(_env_file=None)
    assert (settings.top_k_retrieval, settings.top_k_reranked, settings.rerank_margin) == (30, 10, 4.0)
    assert settings.refusal_threshold == -2.25 and settings.llm_model == "openai/gpt-oss-20b"
    assert settings.use_decomposition and not settings.use_multi_query
    assert settings.qdrant_collection == "driverag_v2"
    assert settings.embedding_model == "intfloat/multilingual-e5-small"


def test_environment_overrides_and_booleans(monkeypatch):
    settings = _load(monkeypatch, TOP_K_RETRIEVAL="40", USE_HYDE="1", USE_DECOMPOSITION="0",
                     RERANK_MARGIN="inf", QDRANT_URL="http://qdrant:6333/")
    assert settings.top_k_retrieval == 40 and settings.use_hyde and not settings.use_decomposition
    assert settings.rerank_margin == float("inf") and settings.qdrant_url == "http://qdrant:6333"


def test_empty_refusal_threshold_disables_the_gate(monkeypatch):
    assert _load(monkeypatch, REFUSAL_THRESHOLD="").refusal_threshold is None


@pytest.mark.parametrize("env, expected", [
    ({"TOP_K_RERANKED": "ten"}, "TOP_K_RERANKED"),
    ({"LLM_REASONING_EFFORT": "max"}, "LLM_REASONING_EFFORT"),
    ({"QDRANT_URL": "localhost:6333"}, "QDRANT_URL: must start with http"),
    ({"MAX_UPLOAD_MB": "0"}, "MAX_UPLOAD_MB"),
    ({"TOP_K_RETRIEVAL": "5", "TOP_K_RERANKED": "10"}, "TOP_K_RERANKED (10) cannot exceed TOP_K_RETRIEVAL (5)"),
    ({"REFUSAL_THRESHOLD": "nan"}, "REFUSAL_THRESHOLD: must be a finite number"),
])
def test_invalid_values_stop_startup_with_the_variable_name(monkeypatch, env, expected):
    with pytest.raises(ConfigError) as error:
        _load(monkeypatch, **env)
    assert expected in str(error.value)


def test_api_key_is_never_shown_in_reprs_or_errors(monkeypatch):
    settings = _load(monkeypatch, GROQ_API_KEY="gsk_secret_value")
    assert "gsk_secret_value" not in repr(settings)
    assert settings.groq_api_key.get_secret_value() == "gsk_secret_value"
    with pytest.raises(ConfigError) as error:
        _load(monkeypatch, GROQ_API_KEY="gsk_secret_value", TOP_K_RERANKED="x")
    assert "gsk_secret_value" not in str(error.value)


def test_unknown_variables_in_the_environment_are_ignored(monkeypatch):
    assert _load(monkeypatch, REDIS_URL="redis://old").top_k_retrieval >= 1
