"""Policy-gated external tools via MCPAdapter (mcp-server-fetch) and open ecology APIs."""

import asyncio
import json
import sys
from typing import Literal, Protocol

from langchain_mcp_adapters.client import MultiServerMCPClient
from pydantic import BaseModel

from app.agent.guardrails import wrap_untrusted_content
from app.agent.ssrf import SsrfBlockedError, safe_https_get, validate_external_url
from app.core.config import Settings
from app.core.logging import get_logger

logger = get_logger(__name__)

_MAX_TOOL_CONTENT_CHARS = 5500
_ALLOWED_ENERGY_CHARTS_COUNTRIES = frozenset(
    {
        "de",
        "fr",
        "pl",
        "es",
        "it",
        "nl",
        "se",
        "at",
        "ch",
        "be",
        "dk",
        "no",
        "cz",
        "pt",
        "fi",
        "ie",
        "hu",
        "ro",
        "bg",
        "gr",
        "hr",
        "si",
        "sk",
        "lt",
        "lv",
        "ee",
        "eu",
    }
)
_SIGNAL_LABELS: dict[int, str] = {
    0: "high fossil share (avoid charging if flexible)",
    1: "moderate renewable share",
    2: "high renewable share (optimal clean charging window)",
}


class ToolExecutionResult(BaseModel):
    """Normalized result returned by external MCP or public REST tools."""

    tool_name: str
    status: Literal["ok", "blocked", "error"]
    summary: str
    content: str = ""
    source_url: str | None = None
    blocked_reason: str | None = None


class ExternalToolRunner(Protocol):
    """Protocol for SSRF-gated external tool runners."""

    async def fetch_apple_environment(self, url: str) -> ToolExecutionResult:
        """Fetch an allowlisted https://apple.com/environment/* page via mcp-server-fetch."""
        ...

    async def fetch_eu_grid_renewables(self, country_code: str = "de") -> ToolExecutionResult:
        """Fetch live electricity grid renewable share from Fraunhofer Energy-Charts."""
        ...

    async def fetch_open_meteo_air_quality(
        self, latitude: float = 50.4501, longitude: float = 30.5234
    ) -> ToolExecutionResult:
        """Fetch live AQI, PM2.5, PM10, and CO2 (ppm) from Open-Meteo Air Quality API."""
        ...

    async def fetch_open_meteo_solar(
        self, latitude: float = 50.4501, longitude: float = 30.5234
    ) -> ToolExecutionResult:
        """Fetch live solar irradiance from Open-Meteo public forecast API."""
        ...


class PolicyGatedToolRunner:
    """Executes pinned mcp-server-fetch and zero-key public ecology APIs behind the SSRF gate."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    async def _fetch_via_mcp(self, url: str) -> str:
        """Invoke pre-installed mcp-server-fetch via langchain-mcp-adapters."""
        client = MultiServerMCPClient(
            {
                "fetch": {
                    "transport": "stdio",
                    "command": sys.executable,
                    "args": ["-m", "mcp_server_fetch"],
                }
            }
        )
        tools = await asyncio.wait_for(
            client.get_tools(server_name="fetch"),
            timeout=self._settings.tool_timeout_seconds,
        )
        fetch_tool = next((t for t in tools if t.name == "fetch"), None)
        if fetch_tool is None:
            raise RuntimeError("mcp-server-fetch did not expose a 'fetch' tool")

        output = await asyncio.wait_for(
            fetch_tool.ainvoke({"url": url, "max_length": _MAX_TOOL_CONTENT_CHARS}),
            timeout=self._settings.tool_timeout_seconds,
        )
        return str(output)

    async def fetch_apple_environment(self, url: str) -> ToolExecutionResult:
        validated_url = await validate_external_url(url)
        try:
            raw_text = await self._fetch_via_mcp(validated_url)
        except Exception as exc:
            logger.warning(
                "mcp_fetch_fallback_direct_safe_get",
                error_type=type(exc).__name__,
            )
            raw_text = await safe_https_get(
                validated_url,
                timeout_seconds=self._settings.tool_timeout_seconds,
            )

        trimmed = raw_text.strip()[:_MAX_TOOL_CONTENT_CHARS]
        wrapped = wrap_untrusted_content("tool_output", trimmed, source=validated_url)
        return ToolExecutionResult(
            tool_name="mcp_fetch_apple_environment",
            status="ok",
            summary=f"Fetched live environmental page from {validated_url}",
            content=wrapped,
            source_url=validated_url,
        )

    async def fetch_eu_grid_renewables(self, country_code: str = "de") -> ToolExecutionResult:
        code = country_code.strip().lower()
        if code not in _ALLOWED_ENERGY_CHARTS_COUNTRIES:
            code = "de"
        url = f"https://api.energy-charts.info/signal?country={code}"
        raw_text = await safe_https_get(url, timeout_seconds=self._settings.tool_timeout_seconds)
        parsed = json.loads(raw_text)

        shares = [v for v in (parsed.get("share") or []) if v is not None]
        signals = [v for v in (parsed.get("signal") or []) if v is not None]
        latest_share = shares[-1] if shares else None
        latest_signal = int(signals[-1]) if signals else None
        signal_desc = (
            _SIGNAL_LABELS.get(latest_signal, f"signal={latest_signal}")
            if latest_signal is not None
            else "unavailable"
        )
        summary_text = (
            f"Fraunhofer Energy-Charts Grid ({code.upper()}): "
            f"renewable_share={latest_share}%, grid_signal={latest_signal} ({signal_desc})."
        )
        wrapped = wrap_untrusted_content("tool_output", summary_text, source=url)
        return ToolExecutionResult(
            tool_name="eu_grid_renewables",
            status="ok",
            summary=summary_text,
            content=wrapped,
            source_url=url,
        )

    async def fetch_open_meteo_air_quality(
        self, latitude: float = 50.4501, longitude: float = 30.5234
    ) -> ToolExecutionResult:
        url = (
            "https://air-quality-api.open-meteo.com/v1/air-quality"
            f"?latitude={latitude:.4f}&longitude={longitude:.4f}"
            "&current=european_aqi,pm2_5,pm10,carbon_dioxide"
        )
        raw_text = await safe_https_get(url, timeout_seconds=self._settings.tool_timeout_seconds)
        parsed = json.loads(raw_text)
        current = parsed.get("current") or {}
        summary_text = (
            f"Open-Meteo Air Quality (lat={latitude:.2f}, lon={longitude:.2f}): "
            f"European AQI={current.get('european_aqi')}, "
            f"PM2.5={current.get('pm2_5')} ug/m3, "
            f"PM10={current.get('pm10')} ug/m3, "
            f"CO2={current.get('carbon_dioxide')} ppm."
        )
        wrapped = wrap_untrusted_content("tool_output", summary_text, source=url)
        return ToolExecutionResult(
            tool_name="open_meteo_air_quality",
            status="ok",
            summary=summary_text,
            content=wrapped,
            source_url=url,
        )

    async def fetch_open_meteo_solar(
        self, latitude: float = 50.4501, longitude: float = 30.5234
    ) -> ToolExecutionResult:
        url = (
            "https://api.open-meteo.com/v1/forecast"
            f"?latitude={latitude:.4f}&longitude={longitude:.4f}"
            "&current=shortwave_radiation,direct_radiation"
        )
        raw_text = await safe_https_get(url, timeout_seconds=self._settings.tool_timeout_seconds)
        parsed = json.loads(raw_text)
        current = parsed.get("current") or {}
        summary_text = (
            f"Open-Meteo solar irradiance (lat={latitude:.2f}, lon={longitude:.2f}): "
            f"shortwave={current.get('shortwave_radiation')} W/m2, "
            f"direct={current.get('direct_radiation')} W/m2."
        )
        wrapped = wrap_untrusted_content("tool_output", summary_text, source=url)
        return ToolExecutionResult(
            tool_name="open_meteo_solar",
            status="ok",
            summary=summary_text,
            content=wrapped,
            source_url=url,
        )


__all__ = [
    "ExternalToolRunner",
    "PolicyGatedToolRunner",
    "SsrfBlockedError",
    "ToolExecutionResult",
]
