"""Cloud LLM client (Gemini primary model cascade with automatic OpenRouter fallback)."""

import asyncio
import json
import re
import time
from collections.abc import AsyncIterator
from typing import Any, Protocol, TypeVar

import httpx
from google import genai
from google.genai import errors as genai_errors
from google.genai import types as genai_types
from pydantic import BaseModel

from app.core.config import Settings
from app.core.logging import get_logger

T = TypeVar("T", bound=BaseModel)
logger = get_logger(__name__)

_RETRYABLE_STATUS_CODES = frozenset({429, 500, 502, 503, 504})
_FENCED_JSON_RE = re.compile(r"```(?:json)?\s*([\s\S]*?)\s*```", re.IGNORECASE)
RATE_LIMIT_COOLDOWN_SECONDS = 60.0
SERVICE_UNAVAILABLE_COOLDOWN_SECONDS = 15.0
_GEMINI_MODEL_COOLDOWNS: dict[str, float] = {}


def clear_gemini_cooldowns() -> None:
    """Reset in-memory Gemini 429 cooldown timers (primarily for tests)."""
    _GEMINI_MODEL_COOLDOWNS.clear()


def extract_json_payload(raw_text: str | None) -> str:
    """Strip Markdown code fences or surrounding prose from structured JSON output."""
    if not raw_text:
        return ""
    stripped = raw_text.strip()
    fence_match = _FENCED_JSON_RE.search(stripped)
    if fence_match:
        return fence_match.group(1).strip()
    first_brace = stripped.find("{")
    last_brace = stripped.rfind("}")
    if first_brace != -1 and last_brace > first_brace:
        return stripped[first_brace : last_brace + 1]
    return stripped


def extract_openrouter_message_text(data: dict[str, Any]) -> str:
    """Safely extract message text from an OpenRouter chat-completions JSON response."""
    choices = data.get("choices") or []
    if not choices or not isinstance(choices[0], dict):
        return ""
    message = choices[0].get("message") or {}
    if not isinstance(message, dict):
        return ""

    content = message.get("content")
    if isinstance(content, str) and content.strip():
        return content
    if isinstance(content, list):
        parts = [
            str(item.get("text"))
            for item in content
            if isinstance(item, dict) and item.get("text") is not None
        ]
        joined = "\n".join(parts).strip()
        if joined:
            return joined

    for reasoning_key in ("reasoning", "reasoning_content"):
        reasoning = message.get(reasoning_key)
        if isinstance(reasoning, str) and "{" in reasoning and "}" in reasoning:
            return reasoning
    return ""


def supports_thinking_budget_zero(model_name: str) -> bool:
    """Return False for Gemini Flash-Lite models that reject thinking_budget=0 with HTTP 400."""
    return "lite" not in model_name.lower()


class AgentLLMClient(Protocol):
    """Protocol for structured and streaming LLM generation inside LangGraph nodes."""

    async def generate_structured(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        response_model: type[T],
        max_output_tokens: int = 1024,
        prefer_fast: bool = False,
    ) -> T:
        """Generate a schema-validated Pydantic response."""
        ...

    def stream_text(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        max_output_tokens: int = 2000,
    ) -> AsyncIterator[str]:
        """Stream text delta chunks."""
        ...


class CloudAgentLLMClient:
    """Google Gemini primary cascade with automatic OpenRouter fallback on 429/5xx."""

    def __init__(
        self,
        settings: Settings,
        *,
        rate_limit_cooldown_seconds: float = RATE_LIMIT_COOLDOWN_SECONDS,
    ) -> None:
        self._settings = settings
        self._rate_limit_cooldown_seconds = rate_limit_cooldown_seconds

    @staticmethod
    def _ordered_models_for_mode(models: list[str], *, prefer_fast: bool) -> list[str]:
        if not prefer_fast:
            return models
        lite_models = [m for m in models if "lite" in m.lower()]
        standard_models = [m for m in models if "lite" not in m.lower()]
        return [*lite_models, *standard_models]

    def _mark_cooldown(self, model_name: str, seconds: float) -> None:
        _GEMINI_MODEL_COOLDOWNS[model_name] = time.monotonic() + seconds

    def _record_error_cooldown(self, model_name: str, exc: Exception) -> None:
        if not isinstance(exc, genai_errors.APIError):
            return
        status_code = getattr(exc, "code", None)
        if status_code == 429:
            self._mark_cooldown(model_name, self._rate_limit_cooldown_seconds)
        elif status_code == 503:
            self._mark_cooldown(model_name, SERVICE_UNAVAILABLE_COOLDOWN_SECONDS)

    @staticmethod
    def _build_continuation_prompt(user_prompt: str, emitted_chunks: list[str]) -> str:
        already_emitted = "".join(emitted_chunks)
        return (
            f"{user_prompt}\n\n"
            "An earlier model already started answering and streamed this exact prefix before a "
            "temporary interruption:\n"
            f"<already_streamed>\n{already_emitted}\n</already_streamed>\n"
            "Continue seamlessly from the exact end of <already_streamed> without repeating any "
            "already-streamed words. Preserve inline citations like [1], [2]."
        )

    def _candidate_gemini_models(self, *, prefer_fast: bool = False) -> list[str]:
        deduped = list(
            dict.fromkeys([self._settings.gemini_model, *self._settings.gemini_fallback_models])
        )
        ordered = self._ordered_models_for_mode(deduped, prefer_fast=prefer_fast)

        now = time.monotonic()
        expired = [m for m, deadline in _GEMINI_MODEL_COOLDOWNS.items() if deadline <= now]
        for model_name in expired:
            _GEMINI_MODEL_COOLDOWNS.pop(model_name, None)

        ready = [m for m in ordered if m not in _GEMINI_MODEL_COOLDOWNS]
        if ready:
            return ready
        if self._settings.openrouter_api_key:
            return []
        return sorted(ordered, key=lambda m: _GEMINI_MODEL_COOLDOWNS.get(m, 0.0))

    @staticmethod
    def _is_retryable(exc: Exception) -> bool:
        if isinstance(exc, TimeoutError):
            return True
        if isinstance(exc, genai_errors.APIError):
            return getattr(exc, "code", None) in _RETRYABLE_STATUS_CODES
        return False

    @staticmethod
    def _build_structured_config(
        *,
        system_prompt: str,
        response_model: type[T],
        max_output_tokens: int,
        use_thinking_budget_zero: bool,
    ) -> genai_types.GenerateContentConfig:
        thinking_config = (
            genai_types.ThinkingConfig(thinking_budget=0) if use_thinking_budget_zero else None
        )
        return genai_types.GenerateContentConfig(
            system_instruction=system_prompt,
            response_mime_type="application/json",
            response_schema=response_model,
            max_output_tokens=max_output_tokens,
            temperature=0.0,
            thinking_config=thinking_config,
        )

    @staticmethod
    def _build_stream_config(
        *,
        system_prompt: str,
        max_output_tokens: int,
        use_thinking_budget_zero: bool,
    ) -> genai_types.GenerateContentConfig:
        thinking_config = (
            genai_types.ThinkingConfig(thinking_budget=0) if use_thinking_budget_zero else None
        )
        return genai_types.GenerateContentConfig(
            system_instruction=system_prompt,
            max_output_tokens=max_output_tokens,
            temperature=0.2,
            thinking_config=thinking_config,
        )

    async def generate_structured(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        response_model: type[T],
        max_output_tokens: int = 1024,
        prefer_fast: bool = False,
    ) -> T:
        last_exc: Exception | None = None
        if self._settings.gemini_api_key:
            client = genai.Client(api_key=self._settings.gemini_api_key)
            candidates = self._candidate_gemini_models(prefer_fast=prefer_fast)
            if not candidates and self._settings.openrouter_api_key:
                logger.info(
                    "agent_llm_openrouter_fallback",
                    reason="gemini_cooldown_active",
                    mode="structured",
                )
            for model_name in candidates:
                thinking_attempts = (
                    [True, False] if supports_thinking_budget_zero(model_name) else [False]
                )
                for attempt_idx, use_thinking in enumerate(thinking_attempts):
                    config = self._build_structured_config(
                        system_prompt=system_prompt,
                        response_model=response_model,
                        max_output_tokens=max_output_tokens,
                        use_thinking_budget_zero=use_thinking,
                    )
                    try:
                        response = await asyncio.wait_for(
                            client.aio.models.generate_content(
                                model=model_name,
                                contents=user_prompt,
                                config=config,
                            ),
                            timeout=self._settings.llm_timeout_seconds,
                        )
                        parsed = getattr(response, "parsed", None)
                        if isinstance(parsed, response_model):
                            return parsed
                        raw_text = getattr(response, "text", None) or ""
                        return response_model.model_validate_json(extract_json_payload(raw_text))
                    except (TimeoutError, genai_errors.APIError) as exc:
                        status_code = getattr(exc, "code", None)
                        self._record_error_cooldown(model_name, exc)
                        if (
                            isinstance(exc, genai_errors.APIError)
                            and status_code == 400
                            and use_thinking
                            and attempt_idx + 1 < len(thinking_attempts)
                        ):
                            logger.warning(
                                "agent_gemini_structured_retry_without_thinking",
                                model=model_name,
                                status_code=status_code,
                            )
                            continue
                        if self._is_retryable(exc) or (
                            isinstance(exc, genai_errors.APIError) and status_code == 400
                        ):
                            last_exc = exc
                            logger.warning(
                                "agent_gemini_structured_retry",
                                model=model_name,
                                status_code=status_code,
                                error_type=type(exc).__name__,
                            )
                            break
                        raise

        if self._settings.openrouter_api_key:
            return await self._openrouter_structured(
                system_prompt=system_prompt,
                user_prompt=user_prompt,
                response_model=response_model,
                max_output_tokens=max_output_tokens,
            )

        if last_exc is not None:
            raise last_exc
        raise RuntimeError("Neither GEMINI_API_KEY nor OPENROUTER_API_KEY is configured")

    async def _openrouter_structured(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        response_model: type[T],
        max_output_tokens: int,
    ) -> T:
        schema_json = json.dumps(response_model.model_json_schema())
        headers = {
            "Authorization": f"Bearer {self._settings.openrouter_api_key}",
            "Content-Type": "application/json",
        }
        attempts: list[tuple[bool, int]] = [
            (True, max(max_output_tokens, 2048)),
            (False, max(max_output_tokens * 2, 3072)),
        ]
        last_exc: Exception | None = None

        async with httpx.AsyncClient(timeout=self._settings.llm_timeout_seconds) as client:
            for use_json_format, token_cap in attempts:
                payload: dict[str, Any] = {
                    "model": self._settings.openrouter_model,
                    "temperature": 0.0,
                    "max_tokens": token_cap,
                    "messages": [
                        {
                            "role": "system",
                            "content": (
                                f"{system_prompt}\n\nReturn strict JSON matching schema:\n"
                                f"{schema_json}"
                            ),
                        },
                        {"role": "user", "content": user_prompt},
                    ],
                }
                if use_json_format:
                    payload["response_format"] = {"type": "json_object"}

                resp = await client.post(
                    f"{self._settings.openrouter_base_url.rstrip('/')}/chat/completions",
                    headers=headers,
                    json=payload,
                )
                resp.raise_for_status()
                data = resp.json()
                raw_content = extract_openrouter_message_text(data)
                json_text = extract_json_payload(raw_content)
                if not json_text:
                    last_exc = ValueError("OpenRouter returned empty structured content")
                    logger.warning(
                        "agent_openrouter_structured_empty_content",
                        use_json_format=use_json_format,
                        token_cap=token_cap,
                    )
                    continue
                try:
                    return response_model.model_validate_json(json_text)
                except Exception as exc:
                    last_exc = exc
                    logger.warning(
                        "agent_openrouter_structured_validation_retry",
                        use_json_format=use_json_format,
                        error_type=type(exc).__name__,
                    )

        if last_exc is not None:
            raise last_exc
        raise ValueError("OpenRouter structured generation failed without response")

    async def stream_text(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        max_output_tokens: int = 2000,
    ) -> AsyncIterator[str]:
        last_exc: Exception | None = None
        emitted_chunks: list[str] = []
        active_prompt = user_prompt

        if self._settings.gemini_api_key:
            client = genai.Client(api_key=self._settings.gemini_api_key)
            candidates = self._candidate_gemini_models(prefer_fast=False)
            if not candidates and self._settings.openrouter_api_key:
                logger.info(
                    "agent_llm_openrouter_fallback",
                    reason="gemini_cooldown_active",
                    mode="stream",
                )
            for model_name in candidates:
                thinking_attempts = (
                    [True, False] if supports_thinking_budget_zero(model_name) else [False]
                )
                for attempt_idx, use_thinking in enumerate(thinking_attempts):
                    config = self._build_stream_config(
                        system_prompt=system_prompt,
                        max_output_tokens=max_output_tokens,
                        use_thinking_budget_zero=use_thinking,
                    )
                    try:
                        stream = await asyncio.wait_for(
                            client.aio.models.generate_content_stream(
                                model=model_name,
                                contents=active_prompt,
                                config=config,
                            ),
                            timeout=self._settings.llm_timeout_seconds,
                        )
                        async for chunk in stream:
                            text_delta = getattr(chunk, "text", None)
                            if text_delta:
                                delta_str = str(text_delta)
                                emitted_chunks.append(delta_str)
                                yield delta_str
                        return
                    except (TimeoutError, genai_errors.APIError) as exc:
                        status_code = getattr(exc, "code", None)
                        self._record_error_cooldown(model_name, exc)
                        if emitted_chunks:
                            if not self._is_retryable(exc):
                                raise
                            last_exc = exc
                            logger.warning(
                                "agent_gemini_stream_midstream_fallback",
                                model=model_name,
                                status_code=status_code,
                                error_type=type(exc).__name__,
                                emitted_chars=sum(len(c) for c in emitted_chunks),
                            )
                            active_prompt = self._build_continuation_prompt(
                                user_prompt, emitted_chunks
                            )
                            break
                        if (
                            isinstance(exc, genai_errors.APIError)
                            and status_code == 400
                            and use_thinking
                            and attempt_idx + 1 < len(thinking_attempts)
                        ):
                            logger.warning(
                                "agent_gemini_stream_retry_without_thinking",
                                model=model_name,
                                status_code=status_code,
                            )
                            continue
                        if self._is_retryable(exc) or (
                            isinstance(exc, genai_errors.APIError) and status_code == 400
                        ):
                            last_exc = exc
                            logger.warning(
                                "agent_gemini_stream_retry",
                                model=model_name,
                                status_code=status_code,
                                error_type=type(exc).__name__,
                            )
                            break
                        raise

        if self._settings.openrouter_api_key:
            try:
                async for delta in self._openrouter_stream_text(
                    system_prompt=system_prompt,
                    user_prompt=active_prompt,
                    max_output_tokens=max_output_tokens,
                ):
                    emitted_chunks.append(delta)
                    yield delta
                return
            except (TimeoutError, httpx.HTTPError) as exc:
                if not emitted_chunks:
                    raise
                last_exc = exc
                logger.warning(
                    "agent_openrouter_stream_midstream_failed",
                    error_type=type(exc).__name__,
                    emitted_chars=sum(len(c) for c in emitted_chunks),
                )

        if emitted_chunks:
            logger.warning(
                "agent_llm_stream_partial_recovered",
                error_type=type(last_exc).__name__ if last_exc else "UnknownError",
                emitted_chars=sum(len(c) for c in emitted_chunks),
            )
            yield "\n\n*(Stream interrupted by temporary upstream overload.)*"
            return

        if last_exc is not None:
            raise last_exc
        raise RuntimeError("Neither GEMINI_API_KEY nor OPENROUTER_API_KEY is configured")

    async def _openrouter_stream_text(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        max_output_tokens: int,
    ) -> AsyncIterator[str]:
        payload: dict[str, Any] = {
            "model": self._settings.openrouter_model,
            "temperature": 0.2,
            "max_tokens": max_output_tokens,
            "stream": True,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        }
        headers = {
            "Authorization": f"Bearer {self._settings.openrouter_api_key}",
            "Content-Type": "application/json",
        }
        async with (
            httpx.AsyncClient(timeout=self._settings.llm_timeout_seconds) as client,
            client.stream(
                "POST",
                f"{self._settings.openrouter_base_url.rstrip('/')}/chat/completions",
                headers=headers,
                json=payload,
            ) as resp,
        ):
            resp.raise_for_status()
            async for line in resp.aiter_lines():
                if not line or not line.startswith("data:"):
                    continue
                data_str = line[5:].strip()
                if data_str == "[DONE]":
                    break
                parsed = json.loads(data_str)
                choices = parsed.get("choices") or []
                if choices:
                    delta = (choices[0].get("delta") or {}).get("content")
                    if delta:
                        yield str(delta)
