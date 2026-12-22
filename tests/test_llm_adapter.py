"""Provider adapter routing and fail-fast credential checks. No live keys."""
from __future__ import annotations

import pytest

from agent.integrations.llm_adapter import (
    LLMConfigError,
    MockAdapter,
    get_adapter,
    normalize_provider,
    resolve_provider_config,
)


def test_aliases_route_to_canonical_providers():
    assert normalize_provider("chatgpt") == "openai"
    assert normalize_provider("claude") == "anthropic"
    assert normalize_provider("grok") == "xai"
    assert normalize_provider("google") == "gemini"
    assert normalize_provider("lm-studio") == "lmstudio"


def test_openai_missing_key_fails_fast(monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    with pytest.raises(LLMConfigError, match="OPENAI_API_KEY"):
        resolve_provider_config("openai")


def test_anthropic_missing_key_fails_fast(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    with pytest.raises(LLMConfigError, match="ANTHROPIC_API_KEY"):
        resolve_provider_config("anthropic")


def test_xai_missing_key_fails_fast(monkeypatch):
    monkeypatch.delenv("XAI_API_KEY", raising=False)
    monkeypatch.delenv("GROK_API_KEY", raising=False)
    with pytest.raises(LLMConfigError, match="XAI_API_KEY"):
        resolve_provider_config("grok")


def test_gemini_missing_key_fails_fast(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    with pytest.raises(LLMConfigError, match="GEMINI_API_KEY"):
        resolve_provider_config("gemini")


def test_local_providers_resolve_without_cloud_keys(monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    ollama = resolve_provider_config("ollama")
    assert ollama.provider == "ollama"
    assert "11434" in (ollama.base_url or "")
    vllm = resolve_provider_config("vllm")
    assert vllm.base_url
    studio = resolve_provider_config("lmstudio")
    assert studio.provider == "lmstudio"


def test_unknown_provider_fails_fast():
    with pytest.raises(LLMConfigError, match="Unknown LLM provider"):
        normalize_provider("not-a-vendor")


def test_no_provider_selected_fails_fast(monkeypatch):
    monkeypatch.delenv("LLM_PROVIDER", raising=False)
    with pytest.raises(LLMConfigError, match="No LLM provider selected"):
        resolve_provider_config(None)


def test_mock_adapter_records_and_returns(monkeypatch):
    adapter = get_adapter(mock=MockAdapter(responses=['{"notes":"ok"}']))
    assert adapter.complete("hi") == '{"notes":"ok"}'
    assert adapter.calls


def test_get_adapter_mock_provider(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "mock")
    adapter = get_adapter()
    text = adapter.complete("fill notes")
    assert "notes" in text
