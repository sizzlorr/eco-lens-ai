"""Unit tests for SSRF policy gate, IP checks, redirect blocking, and external tool degradation."""

import httpx
import pytest

from app.agent.ssrf import SsrfBlockedError, is_ip_safe, safe_https_get, validate_external_url
from app.agent.tools import PolicyGatedToolRunner
from app.core.config import Settings


async def _public_dns(_host: str) -> list[str]:
    return ["93.184.216.34"]


async def test_allowlisted_urls_pass_with_public_dns() -> None:
    urls = [
        "https://www.apple.com/environment/",
        "https://apple.com/environment/pdf/products/iphone/iPhone_16_PER.pdf",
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
            assert "country=fr" in url
            return '{"share":[55.0, 62.5], "signal":[1, 2]}'
        if "air-quality-api.open-meteo.com" in url:
            return '{"current":{"european_aqi":20,"pm2_5":4.9,"pm10":6.4,"carbon_dioxide":455}}'
        return '{"current":{"shortwave_radiation":210.5,"direct_radiation":120.0}}'

    monkeypatch.setattr(tools_module, "safe_https_get", _fake_get)
    runner = PolicyGatedToolRunner(Settings(app_env="test"))

    grid = await runner.fetch_eu_grid_renewables(country_code="fr")
    assert grid.status == "ok"
    assert "FR" in grid.summary and "62.5%" in grid.summary
    assert grid.content.startswith("<untrusted_tool_output")

    aq = await runner.fetch_open_meteo_air_quality()
    assert aq.status == "ok"
    assert "European AQI=20" in aq.summary and "CO2=455 ppm" in aq.summary
    assert aq.content.startswith("<untrusted_tool_output")

    solar = await runner.fetch_open_meteo_solar()
    assert solar.status == "ok"
    assert "210.5 W/m2" in solar.summary
    assert solar.content.startswith("<untrusted_tool_output")
