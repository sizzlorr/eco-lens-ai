"""Policy-gated external tools via MCPAdapter (mcp-server-fetch) and open ecology APIs."""

import asyncio
import json
import re
import sys
import time
from collections import OrderedDict
from dataclasses import dataclass
from datetime import datetime
from html.parser import HTMLParser
from typing import Any, Literal, Protocol
from urllib.parse import urlsplit, urlunsplit

from langchain_mcp_adapters.client import MultiServerMCPClient
from pydantic import BaseModel

from app.agent.guardrails import wrap_untrusted_content
from app.agent.ssrf import SsrfBlockedError, safe_https_get, validate_external_url
from app.core.config import Settings
from app.core.logging import get_logger

logger = get_logger(__name__)

_MAX_TOOL_CONTENT_CHARS = 5500
_MAX_HTML_FETCH_CHARS = 180_000
_TOOL_CACHE_MAX_ENTRIES = 64
_MCP_FETCH_CACHE_TTL_SECONDS = 1800.0  # 30 min (static Apple environment page)
_ECOLOGY_API_CACHE_TTL_SECONDS = 600.0  # 10 min (Energy-Charts 15-min intervals / Open-Meteo)
_MCP_FAILURE_MARKERS = (
    "returned non-zero exit status",
    "failed to fetch",
    "robots.txt",
)
_SKIP_HTML_TAGS = frozenset({"script", "style", "noscript", "svg", "nav", "header", "footer"})
_BLOCK_HTML_TAGS = frozenset(
    {
        "p",
        "div",
        "section",
        "article",
        "h1",
        "h2",
        "h3",
        "h4",
        "h5",
        "h6",
        "li",
        "br",
        "tr",
        "td",
        "th",
    }
)
_HTML_DETECT_RE = re.compile(r"<\s*(?:!doctype|html|body|div|p)\b", re.IGNORECASE)
_ALLOWED_ENERGY_CHARTS_COUNTRIES: dict[str, str] = {
    "at": "Austria",
    "ba": "Bosnia and Herzegovina",
    "be": "Belgium",
    "bg": "Bulgaria",
    "ch": "Switzerland",
    "cy": "Cyprus",
    "cz": "Czechia",
    "de": "Germany",
    "dk": "Denmark",
    "ee": "Estonia",
    "es": "Spain",
    "eu": "European Union",
    "fi": "Finland",
    "fr": "France",
    "ge": "Georgia",
    "gr": "Greece",
    "hr": "Croatia",
    "hu": "Hungary",
    "ie": "Ireland",
    "it": "Italy",
    "lt": "Lithuania",
    "lu": "Luxembourg",
    "lv": "Latvia",
    "md": "Moldova",
    "me": "Montenegro",
    "mk": "North Macedonia",
    "nl": "Netherlands",
    "no": "Norway",
    "pl": "Poland",
    "pt": "Portugal",
    "ro": "Romania",
    "rs": "Serbia",
    "se": "Sweden",
    "si": "Slovenia",
    "sk": "Slovakia",
    "ua": "Ukraine",
    "uk": "United Kingdom",
    "xk": "Kosovo",
}
_SIGNAL_LABELS: dict[int, str] = {
    -1: "grid congestion; reducing or delaying flexible charging is recommended",
    0: "high fossil-fuel share; delaying flexible charging until a cleaner window is recommended",
    1: "moderate renewable share; average charging conditions",
    2: "high renewable share; optimal clean-energy charging window",
}


@dataclass(slots=True)
class _GridSignalSummary:
    """Parsed current interval and daily stats from Energy-Charts API v2 /v2/signal."""

    current_share: float | None = None
    current_signal: int | None = None
    current_time: str | None = None
    timezone: str | None = None
    daily_avg: float | None = None
    peak_share: float | None = None
    peak_time: str | None = None


def _parse_iso_datetime(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        return datetime.fromisoformat(value.strip())
    except ValueError:
        return None


def _parse_energy_charts_v2_signal(parsed: dict[str, Any]) -> _GridSignalSummary:
    """Extract current interval, daily average, and peak renewable window from v2 /signal."""
    raw_tz = parsed.get("timezone")
    timezone = str(raw_tz).strip() if isinstance(raw_tz, str) and raw_tz.strip() else None
    generated_dt = _parse_iso_datetime(parsed.get("generated_at"))

    points: list[tuple[datetime, float, int | None]] = []
    for row in parsed.get("data") or []:
        if not isinstance(row, dict):
            continue
        ts_dt = _parse_iso_datetime(row.get("timestamp"))
        values = row.get("values")
        if ts_dt is None or not isinstance(values, dict):
            continue
        raw_share = values.get("share")
        if raw_share is None:
            continue
        raw_signal = values.get("signal")
        signal_val = int(raw_signal) if raw_signal is not None else None
        points.append((ts_dt, float(raw_share), signal_val))

    if not points:
        return _GridSignalSummary(timezone=timezone)

    selected = points[-1]
    if generated_dt is not None:
        past_or_now = [
            pt
            for pt in points
            if (pt[0].tzinfo is not None) == (generated_dt.tzinfo is not None)
            and pt[0] <= generated_dt
        ]
        selected = past_or_now[-1] if past_or_now else points[0]

    daily_avg = round(sum(pt[1] for pt in points) / len(points), 1)
    peak_pt = max(points, key=lambda pt: pt[1])
    return _GridSignalSummary(
        current_share=selected[1],
        current_signal=selected[2],
        current_time=selected[0].strftime("%H:%M"),
        timezone=timezone,
        daily_avg=daily_avg,
        peak_share=peak_pt[1],
        peak_time=peak_pt[0].strftime("%H:%M"),
    )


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


def _canonicalize_apple_env_url(url: str) -> str:
    """Normalize apple.com/environment URLs to https://www.apple.com/environment/ to avoid 301s."""
    cleaned = url.strip()
    parsed = urlsplit(cleaned)
    host = (parsed.hostname or "").lower()
    if host not in {"apple.com", "www.apple.com"}:
        return cleaned
    netloc = parsed.netloc
    if host == "apple.com":
        netloc = f"www.{netloc}" if not netloc.lower().startswith("www.") else netloc
    path = parsed.path or "/environment/"
    if path == "/environment":
        path = "/environment/"
    return urlunsplit((parsed.scheme, netloc, path, parsed.query, parsed.fragment))


class _ReadableTextParser(HTMLParser):
    """Lightweight stdlib HTML-to-text extractor skipping scripts, styles, and nav chrome."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._skip_depth = 0
        self._in_title = False
        self.title_parts: list[str] = []
        self.description: str = ""
        self._chunks: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        lower = tag.lower()
        if lower in _SKIP_HTML_TAGS:
            self._skip_depth += 1
            return
        if lower == "title":
            self._in_title = True
        elif lower == "meta":
            attr_map = {k.lower(): (v or "") for k, v in attrs}
            if attr_map.get("name", "").lower() == "description" or (
                attr_map.get("property", "").lower() == "og:description" and not self.description
            ):
                content = attr_map.get("content", "").strip()
                if content:
                    self.description = content
        elif self._skip_depth == 0 and lower in _BLOCK_HTML_TAGS:
            self._chunks.append("\n")

    def handle_endtag(self, tag: str) -> None:
        lower = tag.lower()
        if lower in _SKIP_HTML_TAGS and self._skip_depth > 0:
            self._skip_depth -= 1
            return
        if lower == "title":
            self._in_title = False
        elif self._skip_depth == 0 and lower in _BLOCK_HTML_TAGS:
            self._chunks.append("\n")

    def handle_data(self, data: str) -> None:
        if self._in_title:
            self.title_parts.append(data)
        if self._skip_depth > 0:
            return
        self._chunks.append(data)


def extract_readable_text_from_html(raw_text: str) -> str:
    """Strip MCP preamble and HTML chrome, returning deduplicated readable text."""
    lines = raw_text.splitlines()
    while lines and (
        (lines[0].startswith("Content type ") and "cannot be simplified" in lines[0])
        or lines[0].startswith(("Contents of https://", "Contents of http://"))
    ):
        lines.pop(0)
    body = "\n".join(lines).strip()
    if not body:
        return ""
    if not _HTML_DETECT_RE.search(body):
        return re.sub(r"\n{3,}", "\n\n", body)

    parser = _ReadableTextParser()
    parser.feed(body)
    parser.close()

    output_lines: list[str] = []
    title_text = re.sub(r"\s+", " ", "".join(parser.title_parts)).strip()
    if title_text:
        output_lines.append(title_text)
    if parser.description:
        output_lines.append(re.sub(r"\s+", " ", parser.description).strip())

    raw_body_text = "".join(parser._chunks)
    prev_line: str | None = None
    for line in raw_body_text.splitlines():
        compact = re.sub(r"\s+", " ", line).strip()
        if not compact or compact == prev_line:
            continue
        output_lines.append(compact)
        prev_line = compact

    return "\n".join(output_lines)


def _extract_mcp_text(output: Any) -> str:
    """Extract text content from LangChain MCP tool outputs (string or content-block list)."""
    if isinstance(output, str):
        return output
    if isinstance(output, list):
        parts: list[str] = []
        for item in output:
            if isinstance(item, dict) and item.get("text") is not None:
                parts.append(str(item["text"]))
            elif isinstance(item, str):
                parts.append(item)
        if parts:
            return "\n".join(parts)
    return str(output)


class _ToolTtlCache:
    """Bounded in-memory LRU+TTL cache for policy-gated external tool responses."""

    def __init__(self, max_entries: int = _TOOL_CACHE_MAX_ENTRIES) -> None:
        self._max_entries = max(1, max_entries)
        self._entries: OrderedDict[str, tuple[float, ToolExecutionResult]] = OrderedDict()

    def get(self, key: str) -> ToolExecutionResult | None:
        entry = self._entries.get(key)
        if entry is None:
            return None
        expires_at, result = entry
        if time.monotonic() >= expires_at:
            self._entries.pop(key, None)
            return None
        self._entries.move_to_end(key)
        return result.model_copy()

    def set(self, key: str, value: ToolExecutionResult, ttl_seconds: float) -> None:
        if ttl_seconds <= 0 or value.status != "ok":
            return
        now = time.monotonic()
        expired_keys = [k for k, (exp, _) in self._entries.items() if now >= exp]
        for expired_key in expired_keys:
            self._entries.pop(expired_key, None)
        while len(self._entries) >= self._max_entries and key not in self._entries:
            self._entries.popitem(last=False)
        self._entries[key] = (now + ttl_seconds, value.model_copy())
        self._entries.move_to_end(key)

    def clear(self) -> None:
        self._entries.clear()


_TOOL_CACHE = _ToolTtlCache(max_entries=_TOOL_CACHE_MAX_ENTRIES)


def clear_tool_cache() -> None:
    """Clear the shared in-memory external tool TTL cache."""
    _TOOL_CACHE.clear()


class PolicyGatedToolRunner:
    """Executes pinned mcp-server-fetch and zero-key public ecology APIs behind the SSRF gate."""

    def __init__(self, settings: Settings, *, use_cache: bool = True) -> None:
        self._settings = settings
        self._use_cache = use_cache

    def _cache_get(self, key: str, tool_name: str) -> ToolExecutionResult | None:
        if not self._use_cache:
            return None
        cached = _TOOL_CACHE.get(key)
        if cached is not None:
            logger.info("external_tool_cache_hit", tool=tool_name)
        return cached

    def _cache_set(self, key: str, result: ToolExecutionResult, ttl_seconds: float) -> None:
        if self._use_cache:
            _TOOL_CACHE.set(key, result, ttl_seconds)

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
            fetch_tool.ainvoke({"url": url, "max_length": _MAX_HTML_FETCH_CHARS, "raw": True}),
            timeout=self._settings.tool_timeout_seconds,
        )
        text = _extract_mcp_text(output).strip()
        lowered = text.lower()
        if not text or any(marker in lowered for marker in _MCP_FAILURE_MARKERS):
            raise RuntimeError(f"mcp-server-fetch returned unusable output: {text[:160]}")
        return text

    async def fetch_apple_environment(self, url: str) -> ToolExecutionResult:
        canonical_url = _canonicalize_apple_env_url(url)
        validated_url = await validate_external_url(canonical_url)
        cache_key = f"mcp_fetch:{validated_url}"
        cached = self._cache_get(cache_key, "mcp_fetch_apple_environment")
        if cached is not None:
            return cached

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
                max_bytes=_MAX_HTML_FETCH_CHARS,
            )

        readable = extract_readable_text_from_html(raw_text)
        trimmed = readable[:_MAX_TOOL_CONTENT_CHARS]
        wrapped = wrap_untrusted_content("tool_output", trimmed, source=validated_url)
        result = ToolExecutionResult(
            tool_name="mcp_fetch_apple_environment",
            status="ok",
            summary=f"Fetched live environmental page from {validated_url}",
            content=wrapped,
            source_url=validated_url,
        )
        if trimmed:
            self._cache_set(cache_key, result, _MCP_FETCH_CACHE_TTL_SECONDS)
        return result

    async def fetch_eu_grid_renewables(self, country_code: str = "de") -> ToolExecutionResult:
        code = country_code.strip().lower()
        if code not in _ALLOWED_ENERGY_CHARTS_COUNTRIES:
            code = "de"
        cache_key = f"eu_grid_v2:{code}"
        cached = self._cache_get(cache_key, "eu_grid_renewables")
        if cached is not None:
            return cached

        country_name = _ALLOWED_ENERGY_CHARTS_COUNTRIES[code]
        url = f"https://api.energy-charts.info/v2/signal?country={code}"
        raw_text = await safe_https_get(url, timeout_seconds=self._settings.tool_timeout_seconds)
        parsed = json.loads(raw_text)

        summary_data = _parse_energy_charts_v2_signal(parsed)
        if summary_data.current_share is not None:
            signal_desc = (
                _SIGNAL_LABELS.get(summary_data.current_signal, "grid status unavailable")
                if summary_data.current_signal is not None
                else "grid status unavailable"
            )
            if summary_data.current_time and summary_data.timezone:
                time_suffix = f" at {summary_data.current_time} {summary_data.timezone}"
            elif summary_data.current_time:
                time_suffix = f" at {summary_data.current_time}"
            else:
                time_suffix = ""
            summary_text = (
                f"Live electricity grid for {country_name} ({code.upper()}){time_suffix}: "
                f"{summary_data.current_share:.1f}% renewable generation — {signal_desc}. "
                f"Today's renewable share averages {summary_data.daily_avg:.1f}% and peaks at "
                f"{summary_data.peak_share:.1f}% around {summary_data.peak_time} "
                "(source: Fraunhofer ISE Energy-Charts API v2)."
            )
        else:
            summary_text = (
                f"Live electricity grid for {country_name} ({code.upper()}): "
                "renewable share data currently unavailable "
                "(source: Fraunhofer ISE Energy-Charts API v2)."
            )
        wrapped = wrap_untrusted_content("tool_output", summary_text, source=url)
        result = ToolExecutionResult(
            tool_name="eu_grid_renewables",
            status="ok",
            summary=summary_text,
            content=wrapped,
            source_url=url,
        )
        if summary_data.current_share is not None:
            self._cache_set(cache_key, result, _ECOLOGY_API_CACHE_TTL_SECONDS)
        return result

    async def fetch_open_meteo_air_quality(
        self, latitude: float = 50.4501, longitude: float = 30.5234
    ) -> ToolExecutionResult:
        cache_key = f"open_meteo_aq:{latitude:.4f},{longitude:.4f}"
        cached = self._cache_get(cache_key, "open_meteo_air_quality")
        if cached is not None:
            return cached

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
        result = ToolExecutionResult(
            tool_name="open_meteo_air_quality",
            status="ok",
            summary=summary_text,
            content=wrapped,
            source_url=url,
        )
        self._cache_set(cache_key, result, _ECOLOGY_API_CACHE_TTL_SECONDS)
        return result

    async def fetch_open_meteo_solar(
        self, latitude: float = 50.4501, longitude: float = 30.5234
    ) -> ToolExecutionResult:
        cache_key = f"open_meteo_solar:{latitude:.4f},{longitude:.4f}"
        cached = self._cache_get(cache_key, "open_meteo_solar")
        if cached is not None:
            return cached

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
        result = ToolExecutionResult(
            tool_name="open_meteo_solar",
            status="ok",
            summary=summary_text,
            content=wrapped,
            source_url=url,
        )
        self._cache_set(cache_key, result, _ECOLOGY_API_CACHE_TTL_SECONDS)
        return result


__all__ = [
    "ExternalToolRunner",
    "PolicyGatedToolRunner",
    "SsrfBlockedError",
    "ToolExecutionResult",
    "clear_tool_cache",
]
