"""Thin provider-agnostic LLM adapter.

One ``complete()`` contract for OpenAI, Anthropic, xAI/Grok, Gemini, and
local OpenAI-compatible servers (Ollama, vLLM, LM Studio). Missing credentials
fail immediately with an actionable message — no silent fallback loop.
"""
from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from typing import Any, Callable, Optional, Protocol

PROVIDER_ALIASES = {
    "openai": "openai",
    "chatgpt": "openai",
    "anthropic": "anthropic",
    "claude": "anthropic",
    "xai": "xai",
    "grok": "xai",
    "gemini": "gemini",
    "google": "gemini",
    "ollama": "ollama",
    "vllm": "vllm",
    "lmstudio": "lmstudio",
    "lm-studio": "lmstudio",
    "local": "ollama",
    "mock": "mock",
}

SUPPORTED_PROVIDERS = (
    "openai",
    "anthropic",
    "xai",
    "gemini",
    "ollama",
    "vllm",
    "lmstudio",
    "mock",
)

_DEFAULT_MODELS = {
    "openai": "gpt-4o-mini",
    "anthropic": "claude-sonnet-4-5",
    "xai": "grok-2-latest",
    "gemini": "gemini-2.5-flash",
    "ollama": "llama3.2",
    "vllm": "local-model",
    "lmstudio": "local-model",
    "mock": "mock",
}

_DEFAULT_BASE_URLS = {
    "xai": "https://api.x.ai/v1",
    "ollama": "http://127.0.0.1:11434/v1",
    "vllm": "http://127.0.0.1:8000/v1",
    "lmstudio": "http://127.0.0.1:1234/v1",
}


class LLMConfigError(RuntimeError):
    """Chosen provider is missing credentials or endpoint config."""


class Completer(Protocol):
    def complete(self, prompt: str, system: str = "", max_tokens: int = 800) -> str: ...


@dataclass
class ProviderConfig:
    provider: str
    model: str
    api_key: Optional[str]
    base_url: Optional[str]


def normalize_provider(name: Optional[str]) -> str:
    raw = (name or os.environ.get("LLM_PROVIDER") or "").strip().lower()
    if not raw:
        raise LLMConfigError(
            "No LLM provider selected. Set LLM_PROVIDER to one of: "
            + ", ".join(p for p in SUPPORTED_PROVIDERS if p != "mock")
            + ". Example: LLM_PROVIDER=openai and OPENAI_API_KEY=..."
        )
    mapped = PROVIDER_ALIASES.get(raw)
    if not mapped:
        raise LLMConfigError(
            f"Unknown LLM provider {name!r}. Choose one of: "
            + ", ".join(SUPPORTED_PROVIDERS)
        )
    return mapped


def resolve_provider_config(provider: Optional[str] = None) -> ProviderConfig:
    """Resolve provider + credentials. Raises LLMConfigError with a fix hint."""
    name = normalize_provider(provider)
    model_env = {
        "openai": "LLM_OPENAI_MODEL",
        "anthropic": "LLM_ANTHROPIC_MODEL",
        "xai": "LLM_XAI_MODEL",
        "gemini": "LLM_GEMINI_MODEL",
        "ollama": "LLM_OLLAMA_MODEL",
        "vllm": "LLM_VLLM_MODEL",
        "lmstudio": "LLM_LMSTUDIO_MODEL",
        "mock": "LLM_MOCK_MODEL",
    }[name]
    model = (os.environ.get(model_env) or os.environ.get("LLM_MODEL") or _DEFAULT_MODELS[name]).strip()

    if name == "mock":
        return ProviderConfig(provider=name, model=model, api_key="mock", base_url=None)

    if name == "openai":
        key = (os.environ.get("OPENAI_API_KEY") or "").strip()
        if not key:
            raise LLMConfigError(
                "LLM_PROVIDER=openai but OPENAI_API_KEY is missing. "
                "Add OPENAI_API_KEY to .env, or pick another provider."
            )
        return ProviderConfig(name, model, key, None)

    if name == "anthropic":
        key = (os.environ.get("ANTHROPIC_API_KEY") or "").strip()
        if not key:
            raise LLMConfigError(
                "LLM_PROVIDER=anthropic (Claude) but ANTHROPIC_API_KEY is missing. "
                "Add ANTHROPIC_API_KEY to .env, or pick another provider."
            )
        return ProviderConfig(name, model, key, None)

    if name == "xai":
        key = (os.environ.get("XAI_API_KEY") or os.environ.get("GROK_API_KEY") or "").strip()
        if not key:
            raise LLMConfigError(
                "LLM_PROVIDER=xai (Grok) but XAI_API_KEY is missing. "
                "Add XAI_API_KEY to .env (GROK_API_KEY is also accepted)."
            )
        base = (os.environ.get("XAI_BASE_URL") or _DEFAULT_BASE_URLS["xai"]).strip()
        return ProviderConfig(name, model, key, base)

    if name == "gemini":
        key = (os.environ.get("GEMINI_API_KEY") or "").strip()
        if not key:
            raise LLMConfigError(
                "LLM_PROVIDER=gemini but GEMINI_API_KEY is missing. "
                "Add GEMINI_API_KEY to .env, or pick another provider."
            )
        return ProviderConfig(name, model, key, None)

    # Local OpenAI-compatible servers. A dummy key is fine; the base URL is required
    # only when the operator overrides the default.
    base_env = {
        "ollama": "OLLAMA_BASE_URL",
        "vllm": "VLLM_BASE_URL",
        "lmstudio": "LMSTUDIO_BASE_URL",
    }[name]
    base = (os.environ.get(base_env) or _DEFAULT_BASE_URLS[name]).strip()
    if not base:
        raise LLMConfigError(
            f"LLM_PROVIDER={name} but {base_env} is empty. "
            f"Set {base_env} (default {_DEFAULT_BASE_URLS[name]})."
        )
    key = (os.environ.get("LOCAL_LLM_API_KEY") or "local").strip()
    return ProviderConfig(name, model, key, base)


def parse_json_payload(text: str) -> Any:
    """Extract JSON from a model response (plain or fenced)."""
    raw = (text or "").strip()
    match = re.search(r"```(?:json)?\s*([\s\S]+?)\s*```", raw)
    if match:
        raw = match.group(1).strip()
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        start = raw.find("{")
        end = raw.rfind("}")
        if start != -1 and end != -1 and end > start:
            return json.loads(raw[start : end + 1])
        raise ValueError(f"Could not parse JSON from LLM response: {raw[:200]}")


class MockAdapter:
    """Deterministic adapter for tests and --demo without live keys."""

    def __init__(self, responses: Optional[list[str]] = None, handler: Optional[Callable[..., str]] = None):
        self.responses = list(responses or [])
        self.handler = handler
        self.calls: list[dict[str, Any]] = []

    def complete(self, prompt: str, system: str = "", max_tokens: int = 800) -> str:
        from agent.harness.guard import record_external_call

        record_external_call("llm", estimated_usd=0.0, detail="mock")
        self.calls.append({"prompt": prompt, "system": system, "max_tokens": max_tokens})
        if self.handler:
            return self.handler(prompt=prompt, system=system, max_tokens=max_tokens)
        if self.responses:
            return self.responses.pop(0)
        return json.dumps({"notes": "mock"})


class LLMAdapter:
    """Live adapter bound to one resolved provider."""

    def __init__(self, config: ProviderConfig):
        self.config = config

    def complete(self, prompt: str, system: str = "", max_tokens: int = 800) -> str:
        from agent.harness.guard import record_external_call

        record_external_call("llm", estimated_usd=_estimate_llm_usd(max_tokens), detail=self.config.provider)
        name = self.config.provider
        if name == "anthropic":
            return _complete_anthropic(self.config, prompt, system, max_tokens)
        if name == "gemini":
            return _complete_gemini(self.config, prompt, system, max_tokens)
        # openai, xai, ollama, vllm, lmstudio
        return _complete_openai_compatible(self.config, prompt, system, max_tokens)


def get_adapter(
    provider: Optional[str] = None,
    *,
    mock: Optional[MockAdapter] = None,
) -> Completer:
    if mock is not None:
        return mock
    config = resolve_provider_config(provider)
    if config.provider == "mock":
        return MockAdapter()
    return LLMAdapter(config)


def _estimate_llm_usd(max_tokens: int) -> float:
    per_1k = float(os.environ.get("LLM_PER_1K_TOKENS_USD", "0.003"))
    return round((max(1, max_tokens) / 1000.0) * per_1k, 6)


def _complete_openai_compatible(
    config: ProviderConfig, prompt: str, system: str, max_tokens: int
) -> str:
    from openai import OpenAI

    kwargs: dict[str, Any] = {"api_key": config.api_key}
    if config.base_url:
        kwargs["base_url"] = config.base_url
    client = OpenAI(**kwargs)
    messages = []
    if system:
        messages.append({"role": "system", "content": system})
    messages.append({"role": "user", "content": prompt})
    try:
        response = client.chat.completions.create(
            model=config.model,
            max_tokens=max_tokens,
            messages=messages,
        )
    except Exception as exc:
        err = str(exc).lower()
        if "max_tokens" in err and "max_completion_tokens" in err:
            response = client.chat.completions.create(
                model=config.model,
                max_completion_tokens=max_tokens,
                messages=messages,
            )
        else:
            raise RuntimeError(
                f"{config.provider} call failed for model {config.model}: {exc}"
            ) from exc
    content = response.choices[0].message.content or ""
    return content


def _complete_anthropic(
    config: ProviderConfig, prompt: str, system: str, max_tokens: int
) -> str:
    import anthropic

    client = anthropic.Anthropic(api_key=config.api_key)
    response = client.messages.create(
        model=config.model,
        max_tokens=max_tokens,
        system=system or "Respond with JSON only.",
        messages=[{"role": "user", "content": prompt}],
    )
    return response.content[0].text


def _complete_gemini(
    config: ProviderConfig, prompt: str, system: str, max_tokens: int
) -> str:
    import google.generativeai as genai

    genai.configure(api_key=config.api_key)
    model = genai.GenerativeModel(
        model_name=config.model,
        generation_config={"max_output_tokens": max_tokens},
    )
    response = model.generate_content(f"{system}\n\n{prompt}" if system else prompt)
    return response.text or ""
