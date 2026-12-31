"""OpenAI-compatible HTTP provider adapter (Ollama, vLLM, OpenAI, Gemini compat) over httpx."""

from __future__ import annotations

import re
import time
from decimal import ROUND_HALF_UP, Decimal
from urllib.parse import urlparse

import httpx

from evalgate.application.ports import ProviderResponse
from evalgate.domain.models import EvalCase, TokenUsage
from evalgate.infrastructure.judge import ExternalProviderPolicy

_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})
_CITATION_RE = re.compile(r"\[([A-Za-z0-9._-]{1,64})\]")
_QUANT_MS = Decimal("0.000001")


def validate_provider_base_url(base_url: str) -> tuple[str, bool]:
    """Validate provider URL, requiring https:// for non-loopback hosts (Q7-2).

    Returns ``(normalized_base_url, is_loopback)``.
    """
    cleaned = base_url.strip().rstrip("/")
    parsed = urlparse(cleaned)
    scheme = parsed.scheme.lower()
    host = (parsed.hostname or "").lower()
    if not host or scheme not in ("http", "https"):
        raise ValueError("provider base_url must be a valid http(s) URL with hostname")
    is_loopback = host in _LOOPBACK_HOSTS
    if not is_loopback and scheme != "https":
        raise ValueError("non-loopback provider base_url must use https://")
    return cleaned, is_loopback


def _extract_citations(text: str) -> tuple[str, ...]:
    seen: list[str] = []
    for match in _CITATION_RE.findall(text[:100_000]):
        if match not in seen:
            seen.append(match)
    return tuple(seen)


def _estimate_input_tokens(system_prompt: str, query: str) -> int:
    total_chars = len(system_prompt) + len(query)
    return max(1, (total_chars + 3) // 4)


def _nonneg_int(value: object, *, fallback: int = 0) -> int:
    if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
        return value
    return fallback


class OpenAICompatibleProvider:
    """ProviderPort implementation calling POST /chat/completions via httpx."""

    def __init__(
        self,
        *,
        base_url: str,
        model: str,
        api_key: str = "",
        system_prompt: str = "",
        timeout_seconds: float = 30.0,
        policy: ExternalProviderPolicy | None = None,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        cleaned_url, is_loopback = validate_provider_base_url(base_url)
        if not model.strip():
            raise ValueError("model must be a non-empty string")
        if timeout_seconds <= 0:
            raise ValueError("timeout_seconds must be > 0")
        self._base_url = cleaned_url
        self._is_loopback = is_loopback
        self._model = model.strip()
        self._api_key = api_key.strip()
        self._system_prompt = system_prompt
        self._timeout_seconds = timeout_seconds
        self._policy = policy or ExternalProviderPolicy()
        self._transport = transport

    def evaluate(self, case: EvalCase, *, seed: int, repeat_index: int) -> ProviderResponse:
        est_in = _estimate_input_tokens(self._system_prompt, case.query)
        self._policy.check_allowed(
            is_external=not self._is_loopback,
            input_tokens=est_in,
            output_tokens=self._policy.max_output_tokens,
        )

        messages: list[dict[str, str]] = []
        if self._system_prompt:
            messages.append({"role": "system", "content": self._system_prompt})
        messages.append({"role": "user", "content": case.query})

        headers = {"Content-Type": "application/json"}
        if self._api_key:
            headers["Authorization"] = f"Bearer {self._api_key}"

        payload = {
            "model": self._model,
            "messages": messages,
            "temperature": 0,
            "seed": seed + repeat_index,
            "max_tokens": self._policy.max_output_tokens,
        }

        start = time.perf_counter()
        try:
            with httpx.Client(timeout=self._timeout_seconds, transport=self._transport) as client:
                resp = client.post(
                    f"{self._base_url}/chat/completions",
                    headers=headers,
                    json=payload,
                )
            elapsed_ms = (Decimal(str((time.perf_counter() - start) * 1000))).quantize(
                _QUANT_MS, rounding=ROUND_HALF_UP
            )
            if resp.status_code >= 400:
                return ProviderResponse(
                    output_text="",
                    retrieved_doc_ids=(),
                    citations=(),
                    usage=TokenUsage(tokens_in=est_in, tokens_out=0, cached_tokens=0),
                    latency_ms=elapsed_ms,
                    ttft_ms=elapsed_ms,
                    succeeded=False,
                )
            data = resp.json()
            if not isinstance(data, dict):
                raise ValueError("response root must be an object")
            choices = data.get("choices")
            if not isinstance(choices, list) or not choices:
                raise ValueError("response missing choices")
            message = choices[0].get("message") if isinstance(choices[0], dict) else None
            content = message.get("content") if isinstance(message, dict) else None
            if not isinstance(content, str):
                raise ValueError("response missing message content")

            raw_usage = data.get("usage")
            usage_dict = raw_usage if isinstance(raw_usage, dict) else {}
            tokens_in = _nonneg_int(usage_dict.get("prompt_tokens"), fallback=est_in)
            tokens_out = _nonneg_int(
                usage_dict.get("completion_tokens"),
                fallback=max(0, (len(content) + 3) // 4),
            )
            details = usage_dict.get("prompt_tokens_details")
            cached = (
                _nonneg_int(details.get("cached_tokens"), fallback=0)
                if isinstance(details, dict)
                else 0
            )
            cached = min(cached, tokens_in)
            citations = _extract_citations(content)
            return ProviderResponse(
                output_text=content,
                retrieved_doc_ids=citations,
                citations=citations,
                usage=TokenUsage(tokens_in=tokens_in, tokens_out=tokens_out, cached_tokens=cached),
                latency_ms=elapsed_ms,
                ttft_ms=elapsed_ms,
                succeeded=True,
            )
        except (httpx.HTTPError, ValueError, KeyError, TypeError):
            elapsed_ms = (Decimal(str((time.perf_counter() - start) * 1000))).quantize(
                _QUANT_MS, rounding=ROUND_HALF_UP
            )
            return ProviderResponse(
                output_text="",
                retrieved_doc_ids=(),
                citations=(),
                usage=TokenUsage(tokens_in=est_in, tokens_out=0, cached_tokens=0),
                latency_ms=elapsed_ms,
                ttft_ms=elapsed_ms,
                succeeded=False,
            )
