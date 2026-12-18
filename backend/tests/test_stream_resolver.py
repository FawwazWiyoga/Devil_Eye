"""Tests for pluggable StreamResolver adapters and honest failure classification."""

import asyncio

import httpx

from backend.app.core.stream_resolver import StreamResolver
from backend.app.models import StreamResolutionType


def test_resolver_direct_hls_shortcut() -> None:
    resolver = StreamResolver(min_interval_sec=0.0)
    res = asyncio.run(
        resolver.resolve("https://cdn.example.com/live/cam1.m3u8", adapter_name="generic")
    )
    assert res.resolution_type == StreamResolutionType.HLS
    assert res.resolved_url == "https://cdn.example.com/live/cam1.m3u8"
    assert res.reachable is True


def test_resolver_solok_adapter_extracts_target_camera(monkeypatch) -> None:
    class _FakeResp:
        status_code = 200
        url = "https://kominfo.solokkota.go.id/showcctv"
        text = (
            '<script>const rawData = [{"kode_cctv":"SRY01","judul_cctv":"Simpang Surya 1",'
            '"url_cctv":"https://cctv.solokkota.go.id/test/s.m3u8"}];</script>'
        )

    async def _fake_get(self, url, **kwargs):
        return _FakeResp()

    monkeypatch.setattr(httpx.AsyncClient, "get", _fake_get)

    resolver = StreamResolver(min_interval_sec=0.0)
    res = asyncio.run(
        resolver.resolve(
            "https://kominfo.solokkota.go.id/showcctv",
            adapter_name="solok",
            extra_params={"kode_cctv": "SRY01"},
            source_id="diskominfo-solok-sry01",
        )
    )
    assert res.resolution_type == StreamResolutionType.HLS
    assert res.resolved_url == "https://cctv.solokkota.go.id/test/s.m3u8"


def test_resolver_captcha_is_never_bypassed(monkeypatch) -> None:
    class _FakeResp:
        status_code = 200
        url = "https://example.com/protected"
        text = '<html><body><div class="g-recaptcha"></div></body></html>'

    async def _fake_get(self, url, **kwargs):
        return _FakeResp()

    monkeypatch.setattr(httpx.AsyncClient, "get", _fake_get)

    resolver = StreamResolver(min_interval_sec=0.0)
    res = asyncio.run(resolver.resolve("https://example.com/protected"))
    assert res.resolution_type == StreamResolutionType.UNRESOLVED
    assert "CAPTCHA" in res.message
