"""
Provider-agnostic LLM client.

Uses direct HTTP calls via urllib (zero external dependencies) so it works with:
  - Gemini    (provider=gemini)
  - Anthropic (provider=anthropic)
  - OpenAI    (provider=openai)
  - DeepSeek  (provider=deepseek)
  - Groq      (provider=groq)

Falls back to LiteLLM if available for broader compatibility.
"""

from __future__ import annotations

import json
import os
import urllib.request
import urllib.error
from dataclasses import dataclass

from config import AppConfig


# ── Provider → (API URL, env var, model prefix) ─────────────────────
PROVIDER_CONFIG: dict[str, dict] = {
    "gemini": {
        "url": "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}",
        "env_key": "GEMINI_API_KEY",
        "format": "gemini",
    },
    "anthropic": {
        "url": "https://api.anthropic.com/v1/messages",
        "env_key": "ANTHROPIC_API_KEY",
        "format": "anthropic",
    },
    "openai": {
        "url": "https://api.openai.com/v1/chat/completions",
        "env_key": "OPENAI_API_KEY",
        "format": "openai",
    },
    "deepseek": {
        "url": "https://api.deepseek.com/v1/chat/completions",
        "env_key": "DEEPSEEK_API_KEY",
        "format": "openai",
    },
    "groq": {
        "url": "https://api.groq.com/openai/v1/chat/completions",
        "env_key": "GROQ_API_KEY",
        "format": "openai",
    },
}


@dataclass
class LLMResponse:
    content: str
    input_tokens: int = 0
    output_tokens: int = 0
    model: str = ""
    cost_usd: float = 0.0


class LLMClient:
    """Unified LLM client — one interface, any provider."""

    def __init__(self, config: AppConfig):
        self.provider = config.provider.lower()
        self.model = config.model
        self.api_key = config.api_key

        if self.provider not in PROVIDER_CONFIG:
            raise ValueError(
                f"Unknown provider: {self.provider}. "
                f"Supported: {', '.join(PROVIDER_CONFIG.keys())}"
            )

        self.provider_cfg = PROVIDER_CONFIG[self.provider]

        # Set env var for the provider
        env_key = self.provider_cfg["env_key"]
        if self.api_key:
            os.environ[env_key] = self.api_key

    def generate(
        self,
        prompt: str,
        system: str = "",
        temperature: float = 0.3,
        max_tokens: int = 4000,
    ) -> LLMResponse:
        """Generate a completion from any supported provider."""

        # Try LiteLLM first (most robust, handles edge cases)
        try:
            return self._generate_litellm(prompt, system, temperature, max_tokens)
        except ImportError:
            pass

        # Fall back to direct HTTP
        fmt = self.provider_cfg["format"]
        if fmt == "openai":
            return self._generate_openai_format(prompt, system, temperature, max_tokens)
        elif fmt == "anthropic":
            return self._generate_anthropic_format(prompt, system, temperature, max_tokens)
        elif fmt == "gemini":
            return self._generate_gemini_format(prompt, system, temperature, max_tokens)
        else:
            raise RuntimeError(f"No handler for format: {fmt}")

    def _generate_litellm(self, prompt, system, temperature, max_tokens) -> LLMResponse:
        """Use LiteLLM if available."""
        import litellm

        prefix_map = {"gemini": "gemini/", "deepseek": "deepseek/", "groq": "groq/"}
        prefix = prefix_map.get(self.provider, "")
        model_str = f"{prefix}{self.model}"

        messages = []
        if system:
            messages.append({"role": "system", "content": system})
        messages.append({"role": "user", "content": prompt})

        response = litellm.completion(
            model=model_str, messages=messages,
            temperature=temperature, max_tokens=max_tokens,
        )
        content = response.choices[0].message.content or ""
        usage = response.usage

        return LLMResponse(
            content=content,
            input_tokens=usage.prompt_tokens if usage else 0,
            output_tokens=usage.completion_tokens if usage else 0,
            model=model_str,
        )

    def _generate_openai_format(self, prompt, system, temperature, max_tokens) -> LLMResponse:
        """Direct HTTP for OpenAI-compatible APIs (OpenAI, DeepSeek, Groq)."""
        messages = []
        if system:
            messages.append({"role": "system", "content": system})
        messages.append({"role": "user", "content": prompt})

        body = {
            "model": self.model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
        }

        url = self.provider_cfg["url"]
        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {self.api_key}",
        }

        data = self._http_post(url, body, headers)
        content = data["choices"][0]["message"]["content"]
        usage = data.get("usage", {})

        return LLMResponse(
            content=content,
            input_tokens=usage.get("prompt_tokens", 0),
            output_tokens=usage.get("completion_tokens", 0),
            model=self.model,
        )

    def _generate_anthropic_format(self, prompt, system, temperature, max_tokens) -> LLMResponse:
        """Direct HTTP for Anthropic API."""
        body = {
            "model": self.model,
            "max_tokens": max_tokens,
            "temperature": temperature,
            "messages": [{"role": "user", "content": prompt}],
        }
        if system:
            body["system"] = system

        url = self.provider_cfg["url"]
        headers = {
            "Content-Type": "application/json",
            "x-api-key": self.api_key,
            "anthropic-version": "2023-06-01",
        }

        data = self._http_post(url, body, headers)
        content = data["content"][0]["text"]
        usage = data.get("usage", {})

        return LLMResponse(
            content=content,
            input_tokens=usage.get("input_tokens", 0),
            output_tokens=usage.get("output_tokens", 0),
            model=self.model,
        )

    def _generate_gemini_format(self, prompt, system, temperature, max_tokens) -> LLMResponse:
        """Direct HTTP for Google Gemini API."""
        contents = []
        if system:
            prompt = f"{system}\n\n{prompt}"

        contents.append({"parts": [{"text": prompt}]})

        body = {
            "contents": contents,
            "generationConfig": {
                "temperature": temperature,
                "maxOutputTokens": max_tokens,
            },
        }

        url = self.provider_cfg["url"].format(model=self.model, api_key=self.api_key)
        headers = {"Content-Type": "application/json"}

        data = self._http_post(url, body, headers)
        content = data["candidates"][0]["content"]["parts"][0]["text"]
        usage = data.get("usageMetadata", {})

        return LLMResponse(
            content=content,
            input_tokens=usage.get("promptTokenCount", 0),
            output_tokens=usage.get("candidatesTokenCount", 0),
            model=self.model,
        )

    def _http_post(self, url: str, body: dict, headers: dict) -> dict:
        """Make an HTTP POST request and return parsed JSON."""
        data = json.dumps(body).encode("utf-8")
        req = urllib.request.Request(url, data=data, headers=headers, method="POST")

        try:
            with urllib.request.urlopen(req, timeout=120) as resp:
                return json.loads(resp.read())
        except urllib.error.HTTPError as e:
            error_body = e.read().decode("utf-8", errors="replace")
            raise RuntimeError(
                f"LLM API error ({e.code}): {error_body[:500]}"
            ) from e
        except Exception as e:
            raise RuntimeError(f"LLM API request failed: {e}") from e

    def test_connection(self) -> bool:
        """Quick health check."""
        try:
            resp = self.generate(prompt="Say OK", max_tokens=5, temperature=0)
            return len(resp.content) > 0
        except Exception:
            return False
