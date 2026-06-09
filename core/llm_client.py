"""
LLM client wrapping the OpenAI SDK pointed at Ollama.

Two named tiers (`reasoning` / `cheap`) plus an embedding model — all
configured via .env. The OpenAI SDK is endpoint-agnostic: setting
`base_url` to Ollama's OpenAI-compatible API makes the same code work
against either provider, with no further branching.

OpenInference instrumentation patches the SDK at import time (via
`ops.observability.init_tracing`, which must be called first), so calls
made here surface as traces in Phoenix automatically.
"""

from __future__ import annotations

import logging
import time
from functools import lru_cache
from typing import Any, Literal

from openai import OpenAI
from pydantic import BaseModel, ConfigDict
from tenacity import retry, stop_after_attempt, wait_exponential

from core.config import get_settings


logger = logging.getLogger(__name__)


Tier = Literal["reasoning", "cheap"]


class UsageMetrics(BaseModel):
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    latency_ms: float = 0.0
    model: str = ""


class ChatResponse(BaseModel):
    """Adapter type — keeps callers free of openai SDK details."""

    model_config = ConfigDict(arbitrary_types_allowed=True)

    content: str
    tool_calls: list[dict[str, Any]] | None = None
    usage: UsageMetrics


@lru_cache(maxsize=1)
def get_openai_client() -> OpenAI:
    """Single shared OpenAI client."""
    settings = get_settings()
    return OpenAI(
        api_key=settings.openai.api_key,
        base_url=settings.openai.base_url,
    )


def _resolve_model(tier: Tier) -> str:
    settings = get_settings()
    if tier == "reasoning":
        return settings.openai.model_reasoning
    if tier == "cheap":
        return settings.openai.model_cheap
    raise ValueError(f"Unknown tier: {tier!r}")


@retry(
    reraise=True,
    stop=stop_after_attempt(3),
    wait=wait_exponential(multiplier=1, min=1, max=10),
)
def chat(
    messages: list[dict[str, Any]],
    *,
    tier: Tier = "reasoning",
    model: str | None = None,
    response_format: dict[str, Any] | None = None,
    tools: list[dict[str, Any]] | None = None,
    temperature: float | None = None,
    max_tokens: int | None = None,
    reasoning_effort: Literal["none", "low", "medium", "high"] | None = None,
) -> ChatResponse:
    """
    Send chat messages to the configured model.

    Args:
        messages: OpenAI-style list of role/content dicts.
        tier: "reasoning" (capable) or "cheap" (fast). Default: reasoning.
        model: explicit model id (overrides tier).
        response_format: structured outputs spec, e.g. {"type": "json_object"}.
        tools: function-calling tool definitions.
        temperature: override default temperature.
        max_tokens: cap on completion tokens.
        reasoning_effort: controls "thinking" depth on models that support it
            (qwen3.x, gpt-oss, o1-class). Pass "none" to suppress thinking and
            get a direct answer; useful for cheap/structured calls where the
            agent already controls the reasoning loop.

    Returns:
        ChatResponse with content, tool_calls (if any), and usage metrics.
    """
    settings = get_settings()
    client = get_openai_client()
    model_name = model or _resolve_model(tier)
    eff_temp = settings.openai.temperature if temperature is None else float(temperature)

    kwargs: dict[str, Any] = {
        "model": model_name,
        "messages": messages,
        "temperature": eff_temp,
    }
    if response_format is not None:
        kwargs["response_format"] = response_format
    if tools is not None:
        kwargs["tools"] = tools
    if max_tokens is not None:
        kwargs["max_tokens"] = max_tokens
    if reasoning_effort is not None:
        # Forwarded to Ollama via extra_body so the OpenAI SDK doesn't strip it.
        kwargs["extra_body"] = {"reasoning_effort": reasoning_effort}

    started = time.perf_counter()
    response = client.chat.completions.create(**kwargs)
    latency_ms = (time.perf_counter() - started) * 1000.0

    choice = response.choices[0]
    content = choice.message.content or ""
    tool_calls = None
    if getattr(choice.message, "tool_calls", None):
        tool_calls = [
            {
                "id": tc.id,
                "type": tc.type,
                "function": {
                    "name": tc.function.name,
                    "arguments": tc.function.arguments,
                },
            }
            for tc in choice.message.tool_calls
        ]

    usage_obj = getattr(response, "usage", None)
    metrics = UsageMetrics(
        prompt_tokens=getattr(usage_obj, "prompt_tokens", 0) or 0,
        completion_tokens=getattr(usage_obj, "completion_tokens", 0) or 0,
        total_tokens=getattr(usage_obj, "total_tokens", 0) or 0,
        latency_ms=round(latency_ms, 2),
        model=model_name,
    )

    logger.info(
        "llm_call | tier=%s | model=%s | prompt=%d | completion=%d | latency_ms=%.2f",
        tier,
        model_name,
        metrics.prompt_tokens,
        metrics.completion_tokens,
        latency_ms,
    )

    return ChatResponse(content=content, tool_calls=tool_calls, usage=metrics)


@retry(
    reraise=True,
    stop=stop_after_attempt(3),
    wait=wait_exponential(multiplier=1, min=1, max=10),
)
def embed(texts: list[str]) -> list[list[float]]:
    """Embed a batch of texts using the configured embed model."""
    settings = get_settings()
    client = get_openai_client()
    response = client.embeddings.create(
        model=settings.openai.embed_model,
        input=texts,
    )
    return [d.embedding for d in response.data]
