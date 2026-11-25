"""Cloud LLM client (Gemini primary model cascade with automatic OpenRouter fallback)."""

import asyncio
import json
import re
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


def extract_json_payload(raw_text: str) -> str:
    """Strip Markdown code fences or surrounding prose from structured JSON output."""
    stripped = raw_text.strip()
    fence_match = _FENCED_JSON_RE.search(stripped)
    if fence_match:
        return fence_match.group(1).strip()
    first_brace = stripped.find("{")
    last_brace = stripped.rfind("}")
    if first_brace != -1 and last_brace > first_brace:
        return stripped[first_brace : last_brace + 1]
    return stripped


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

    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    def _candidate_gemini_models(self) -> list[str]:
        return list(
            dict.fromkeys([self._settings.gemini_model, *self._settings.gemini_fallback_models])
        )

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
    ) -> T:
        last_exc: Exception | None = None
        if self._settings.gemini_api_key:
            client = genai.Client(api_key=self._settings.gemini_api_key)
            for model_name in self._candidate_gemini_models():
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
        payload = {
            "model": self._settings.openrouter_model,
            "temperature": 0.0,
            "max_tokens": max_output_tokens,
            "response_format": {"type": "json_object"},
            "messages": [
                {
                    "role": "system",
                    "content": (
                        f"{system_prompt}\n\nReturn strict JSON matching schema:\n{schema_json}"
                    ),
                },
                {"role": "user", "content": user_prompt},
            ],
        }
        headers = {
            "Authorization": f"Bearer {self._settings.openrouter_api_key}",
            "Content-Type": "application/json",
        }
        async with httpx.AsyncClient(timeout=self._settings.llm_timeout_seconds) as client:
            resp = await client.post(
                f"{self._settings.openrouter_base_url.rstrip('/')}/chat/completions",
                headers=headers,
                json=payload,
            )
            resp.raise_for_status()
            data = resp.json()
        raw_content = data["choices"][0]["message"]["content"]
        return response_model.model_validate_json(extract_json_payload(raw_content))

    async def stream_text(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        max_output_tokens: int = 2000,
    ) -> AsyncIterator[str]:
        last_exc: Exception | None = None
        if self._settings.gemini_api_key:
            client = genai.Client(api_key=self._settings.gemini_api_key)
            for model_name in self._candidate_gemini_models():
                thinking_attempts = (
                    [True, False] if supports_thinking_budget_zero(model_name) else [False]
                )
                for attempt_idx, use_thinking in enumerate(thinking_attempts):
                    emitted_any = False
                    config = self._build_stream_config(
                        system_prompt=system_prompt,
                        max_output_tokens=max_output_tokens,
                        use_thinking_budget_zero=use_thinking,
                    )
                    try:
                        stream = await asyncio.wait_for(
                            client.aio.models.generate_content_stream(
                                model=model_name,
                                contents=user_prompt,
                                config=config,
                            ),
                            timeout=self._settings.llm_timeout_seconds,
                        )
                        async for chunk in stream:
                            text_delta = getattr(chunk, "text", None)
                            if text_delta:
                                emitted_any = True
                                yield str(text_delta)
                        return
                    except (TimeoutError, genai_errors.APIError) as exc:
                        if emitted_any:
                            raise
                        status_code = getattr(exc, "code", None)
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
            async for delta in self._openrouter_stream_text(
                system_prompt=system_prompt,
                user_prompt=user_prompt,
                max_output_tokens=max_output_tokens,
            ):
                yield delta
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
