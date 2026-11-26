"""Unit tests for SSRF policy gate, IP checks, redirect blocking, and external tool degradation."""

import json

import httpx
import pytest

from app.agent.ssrf import SsrfBlockedError, is_ip_safe, safe_https_get, validate_external_url
from app.agent.tools import (
    PolicyGatedToolRunner,
    ToolExecutionResult,
    _canonicalize_apple_env_url,
    _ToolTtlCache,
    extract_readable_text_from_html,
)
from app.core.config import Settings


async def _public_dns(_host: str) -> list[str]:
    return ["93.184.216.34"]


async def test_allowlisted_urls_pass_with_public_dns() -> None:
    urls = [
        "https://www.apple.com/environment/",
        "https://apple.com/environment/pdf/products/iphone/iPhone_16_PER.pdf",
        "https://api.energy-charts.info/v2/signal?country=de",
        "https://api.energy-charts.info/v2/ren_share_daily_avg?country=fr&year=-1",
        "https://api.energy-charts.info/signal?country=de",
        "https://air-quality-api.open-meteo.com/v1/air-quality?latitude=50.45&longitude=30.52",
        "https://api.open-meteo.com/v1/forecast?latitude=51.5&longitude=-0.1",
    ]
    for url in urls:
        validated = await validate_external_url(url, dns_resolver=_public_dns)
        assert validated == url


@pytest.mark.parametrize(
    "bad_url",
    [
        "http://www.apple.com/environment/",
        "https://evil.example.com/environment/",
        "https://api.carbonintensity.org.uk/intensity",
        "https://www.apple.com/shop/buy-iphone",
        "https://user:pass@www.apple.com/environment/",
        "https://www.apple.com:8443/environment/",
        "https://127.0.0.1/environment/",
        "https://169.254.169.254/latest/meta-data/",
        "https://192.168.1.1/admin",
    ],
)
async def test_ssrf_blocks_disallowed_schemes_domains_paths_ports_and_ips(bad_url: str) -> None:
    with pytest.raises(SsrfBlockedError):
        await validate_external_url(bad_url, dns_resolver=_public_dns)


@pytest.mark.parametrize(
    "private_ip",
    [
        "127.0.0.1",
        "10.0.0.5",
        "172.16.0.1",
        "192.168.1.10",
        "169.254.169.254",
        "::1",
        "fe80::1",
        "::ffff:127.0.0.1",
        "::ffff:192.168.1.1",
    ],
)
async def test_ssrf_blocks_dns_rebinding_to_private_or_link_local_ips(private_ip: str) -> None:
    assert is_ip_safe(private_ip) is False

    async def _rebound_dns(_host: str) -> list[str]:
        return [private_ip]

    with pytest.raises(SsrfBlockedError, match="private_or_loopback_ip_blocked"):
        await validate_external_url(
            "https://www.apple.com/environment/",
            dns_resolver=_rebound_dns,
        )


async def test_safe_https_get_blocks_http_redirects(monkeypatch: pytest.MonkeyPatch) -> None:
    class _FakeClient:
        def __init__(self, **_kwargs: object) -> None:
            pass

        async def __aenter__(self) -> "_FakeClient":
            return self

        async def __aexit__(self, *_args: object) -> None:
            return None

        async def get(self, url: str) -> httpx.Response:
            return httpx.Response(
                status_code=302,
                headers={"location": "http://127.0.0.1/secret"},
                request=httpx.Request("GET", url),
            )

    monkeypatch.setattr(httpx, "AsyncClient", _FakeClient)

    with pytest.raises(SsrfBlockedError, match="redirect_blocked"):
        await safe_https_get(
            "https://www.apple.com/environment/",
            dns_resolver=_public_dns,
        )


async def test_policy_gated_tool_runner_parses_open_ecology_apis(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.agent import tools as tools_module

    async def _fake_get(url: str, **_kwargs: object) -> str:
        if "energy-charts.info" in url:
            assert "/v2/signal?country=fr" in url
            return json.dumps(
                {
                    "schema_version": "2.0",
                    "timezone": "Europe/Paris",
                    "generated_at": "2026-11-26T09:10:00+01:00",
                    "data": [
                        {
                            "timestamp": "2026-11-26T08:45:00+01:00",
                            "values": {"share": 40.0, "signal": 1},
                        },
                        {
                            "timestamp": "2026-11-26T09:00:00+01:00",
                            "values": {"share": 62.5, "signal": 2},
                        },
                        {
                            "timestamp": "2026-11-26T13:30:00+01:00",
                            "values": {"share": 77.5, "signal": 2},
                        },
                    ],
                }
            )
        if "air-quality-api.open-meteo.com" in url:
            return '{"current":{"european_aqi":20,"pm2_5":4.9,"pm10":6.4,"carbon_dioxide":455}}'
        return '{"current":{"shortwave_radiation":210.5,"direct_radiation":120.0}}'

    monkeypatch.setattr(tools_module, "safe_https_get", _fake_get)
    runner = PolicyGatedToolRunner(Settings(app_env="test"))

    grid = await runner.fetch_eu_grid_renewables(country_code="fr")
    assert grid.status == "ok"
    assert "France" in grid.summary and "FR" in grid.summary
    assert "09:00 Europe/Paris" in grid.summary
    assert "62.5%" in grid.summary
    assert "60.0%" in grid.summary
    assert "77.5% around 13:30" in grid.summary
    assert "optimal clean-energy charging window" in grid.summary
    assert "grid_signal=" not in grid.summary and "renewable_share=" not in grid.summary
    assert grid.content.startswith("<untrusted_tool_output")

    aq = await runner.fetch_open_meteo_air_quality()
    assert aq.status == "ok"
    assert "European AQI=20" in aq.summary and "CO2=455 ppm" in aq.summary
    assert aq.content.startswith("<untrusted_tool_output")

    solar = await runner.fetch_open_meteo_solar()
    assert solar.status == "ok"
    assert "210.5 W/m2" in solar.summary
    assert solar.content.startswith("<untrusted_tool_output")


async def test_energy_charts_v2_countries_congestion_and_empty_data(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.agent import tools as tools_module

    payloads: dict[str, dict[str, object]] = {
        "ua": {
            "schema_version": "2.0",
            "timezone": "Europe/Kyiv",
            "generated_at": "2026-11-26T10:05:00+02:00",
            "data": [
                {
                    "timestamp": "2026-11-26T10:00:00+02:00",
                    "values": {"share": 24.3, "signal": -1},
                }
            ],
        },
        "uk": {
            "schema_version": "2.0",
            "timezone": "Europe/London",
            "data": [],
        },
    }

    async def _fake_get(url: str, **_kwargs: object) -> str:
        code = url.split("country=")[-1]
        return json.dumps(payloads[code])

    monkeypatch.setattr(tools_module, "safe_https_get", _fake_get)
    runner = PolicyGatedToolRunner(Settings(app_env="test"))

    ua_res = await runner.fetch_eu_grid_renewables(country_code="ua")
    assert "Ukraine (UA)" in ua_res.summary
    assert "24.3% renewable generation" in ua_res.summary
    assert "grid congestion" in ua_res.summary

    uk_res = await runner.fetch_eu_grid_renewables(country_code="uk")
    assert "United Kingdom (UK)" in uk_res.summary
    assert "currently unavailable" in uk_res.summary


def test_extract_readable_text_and_canonicalize_apple_env_url() -> None:
    assert _canonicalize_apple_env_url("https://apple.com/environment") == (
        "https://www.apple.com/environment/"
    )
    assert _canonicalize_apple_env_url("https://www.apple.com/environment/pdf/r.pdf") == (
        "https://www.apple.com/environment/pdf/r.pdf"
    )

    raw_mcp = (
        "Content type text/html; charset=utf-8 cannot be simplified to markdown, "
        "but here is the raw content:\n"
        "Contents of https://www.apple.com/environment/:\n"
        "<!DOCTYPE html><html><head>"
        "<title>Environment - Apple</title>"
        '<meta name="description" content="Apple 2030 carbon neutral goal">'
        "<style>.hidden{display:none}</style>"
        "<script>console.log('ignore me')</script>"
        "</head><body>"
        "<nav>Store Mac iPad</nav>"
        "<main><h1>Apple 2030</h1><p>100% clean electricity for manufacturing.</p></main>"
        "<footer>Copyright Apple</footer>"
        "</body></html>"
    )
    cleaned = extract_readable_text_from_html(raw_mcp)
    assert "Environment - Apple" in cleaned
    assert "Apple 2030 carbon neutral goal" in cleaned
    assert "100% clean electricity for manufacturing." in cleaned
    assert "ignore me" not in cleaned
    assert "Store Mac iPad" not in cleaned
    assert "cannot be simplified" not in cleaned


async def test_fetch_apple_environment_falls_back_on_mcp_error_and_extracts_text(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.agent import tools as tools_module

    async def _fake_validate(url: str, **_kwargs: object) -> str:
        assert url == "https://www.apple.com/environment/"
        return url

    async def _broken_mcp(_self: PolicyGatedToolRunner, _url: str) -> str:
        raise RuntimeError("mcp-server-fetch returned unusable output")

    async def _fake_get(url: str, **_kwargs: object) -> str:
        assert url == "https://www.apple.com/environment/"
        return (
            "<html><body><h1>Apple 2030</h1>"
            "<p>Carbon neutral across our footprint.</p></body></html>"
        )

    monkeypatch.setattr(tools_module, "validate_external_url", _fake_validate)
    monkeypatch.setattr(PolicyGatedToolRunner, "_fetch_via_mcp", _broken_mcp)
    monkeypatch.setattr(tools_module, "safe_https_get", _fake_get)

    runner = PolicyGatedToolRunner(Settings(app_env="test"))
    res = await runner.fetch_apple_environment("https://apple.com/environment")
    assert res.status == "ok"
    assert res.source_url == "https://www.apple.com/environment/"
    assert "Carbon neutral across our footprint." in res.content
    assert "<html>" not in res.content


async def test_eu_grid_tool_caches_valid_responses_until_ttl_and_skips_empty_data(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.agent import tools as tools_module

    now = [1000.0]
    monkeypatch.setattr(tools_module.time, "monotonic", lambda: now[0])

    calls = {"fr": 0, "uk": 0}

    async def _fake_get(url: str, **_kwargs: object) -> str:
        code = url.split("country=")[-1]
        calls[code] += 1
        if code == "uk":
            return json.dumps({"schema_version": "2.0", "timezone": "Europe/London", "data": []})
        return json.dumps(
            {
                "schema_version": "2.0",
                "timezone": "Europe/Paris",
                "generated_at": "2026-11-26T09:10:00+01:00",
                "data": [
                    {
                        "timestamp": "2026-11-26T09:00:00+01:00",
                        "values": {"share": 54.0, "signal": 2},
                    }
                ],
            }
        )

    monkeypatch.setattr(tools_module, "safe_https_get", _fake_get)
    runner_one = PolicyGatedToolRunner(Settings(app_env="test"))
    runner_two = PolicyGatedToolRunner(Settings(app_env="test"))

    first = await runner_one.fetch_eu_grid_renewables("fr")
    second = await runner_two.fetch_eu_grid_renewables("fr")
    assert calls["fr"] == 1
    assert first.summary == second.summary

    now[0] += 601.0
    await runner_two.fetch_eu_grid_renewables("fr")
    assert calls["fr"] == 2

    # Empty/unavailable results should not be cached.
    await runner_one.fetch_eu_grid_renewables("uk")
    await runner_two.fetch_eu_grid_renewables("uk")
    assert calls["uk"] == 2


async def test_apple_environment_cache_still_enforces_ssrf_validation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.agent import tools as tools_module

    counts = {"validate": 0, "mcp": 0}

    async def _fake_validate(url: str, **_kwargs: object) -> str:
        counts["validate"] += 1
        return url

    async def _fake_mcp(_self: PolicyGatedToolRunner, _url: str) -> str:
        counts["mcp"] += 1
        return "<html><body><p>Apple 2030 clean energy update.</p></body></html>"

    monkeypatch.setattr(tools_module, "validate_external_url", _fake_validate)
    monkeypatch.setattr(PolicyGatedToolRunner, "_fetch_via_mcp", _fake_mcp)

    runner = PolicyGatedToolRunner(Settings(app_env="test"))
    first = await runner.fetch_apple_environment("https://apple.com/environment")
    second = await runner.fetch_apple_environment("https://www.apple.com/environment/")

    assert counts["validate"] == 2
    assert counts["mcp"] == 1
    assert first.content == second.content


def test_tool_ttl_cache_evicts_least_recently_used_entry() -> None:
    cache = _ToolTtlCache(max_entries=2)
    r1 = ToolExecutionResult(tool_name="t1", status="ok", summary="one")
    r2 = ToolExecutionResult(tool_name="t2", status="ok", summary="two")
    r3 = ToolExecutionResult(tool_name="t3", status="ok", summary="three")

    cache.set("k1", r1, 60.0)
    cache.set("k2", r2, 60.0)
    assert cache.get("k1") is not None  # marks k1 as most recently used
    cache.set("k3", r3, 60.0)

    assert cache.get("k2") is None
    assert cache.get("k1") is not None
    assert cache.get("k3") is not None
