"""Tests for SourceRegistry loading, querying, extending, and coverage summary."""

import shutil
from pathlib import Path

from backend.app.config import AppSettings
from backend.app.core.source_registry import SourceRegistry
from backend.app.models import (
    CCTVSourceCreate,
    SourceCategory,
    SourceStatusEnum,
    StreamResolutionType,
)


def test_registry_loads_seed_sources_and_queries() -> None:
    settings = AppSettings()
    reg = SourceRegistry(settings.sources_file)
    all_sources = reg.list_all()
    assert len(all_sources) >= 12

    sumbar = reg.query(province="Sumatera Barat")
    assert any(s.city == "Kota Solok" for s in sumbar)

    tolls = reg.query(category="toll_road")
    assert len(tolls) >= 2


def test_registry_add_source_and_summary(tmp_path: Path) -> None:
    dst = tmp_path / "sources.json"
    shutil.copyfile(AppSettings().sources_file, dst)

    reg = SourceRegistry(dst)
    initial_count = len(reg.list_all())

    created = reg.add_source(
        CCTVSourceCreate(
            name="Test Simpang",
            city="Bukittinggi",
            province="Sumatera Barat",
            category=SourceCategory.ATCS_CITY,
            portal_url="https://example.go.id/cctv",
            latitude=-0.3055,
            longitude=100.3692,
        ),
        persist=True,
    )
    assert created.id == "bukittinggi-test-simpang"

    reg_reloaded = SourceRegistry(dst)
    assert len(reg_reloaded.list_all()) == initial_count + 1

    reg_reloaded.update_runtime_status(
        created.id,
        status=SourceStatusEnum.CONNECTED,
        resolution_type=StreamResolutionType.HLS,
        resolved_stream_url="https://example.go.id/live.m3u8",
        last_checked_utc="2026-12-18T00:00:00Z",
    )
    summary = reg_reloaded.summary()
    assert summary["checked_count"] == 1
    assert summary["resolved_count"] == 1
    assert summary["resolver_success_rate_pct"] == 100.0
