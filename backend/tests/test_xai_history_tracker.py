"""Tests for history store, lightweight tracker, XAI heatmap, calibration, and Ollama fallback."""

from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
from fastapi.testclient import TestClient

from backend.app.core.explainable_ai import (
    analyze_traffic_state,
    find_matching_sources,
    get_thresholds_for_source,
)
from backend.app.core.history_store import TrafficHistoryStore
from backend.app.core.ollama_client import LocalOllamaClient
from backend.app.core.xai_heatmap import generate_density_heatmap
from backend.app.detection.tracker import LightweightTracker
from backend.app.main import create_app


def test_history_store_record_trend_and_predict(tmp_path: Path) -> None:
    store = TrafficHistoryStore(tmp_path / "test_history.db")
    for score, veh in [(2.0, 2), (4.0, 4), (7.0, 8), (10.0, 11)]:
        store.record(
            source_id="bkt-1",
            source_name="Simpang Pasar Banto",
            city="Kota Bukittinggi",
            vehicle_count=veh,
            person_count=1,
            total_detections=veh + 1,
            density_score=score,
            status="Padat" if score >= 5.5 else "Lancar",
            weather_desc="Berawan",
            temp_c=23.0,
            local_hour=10,
        )

    recent = store.get_recent(source_id="bkt-1", limit=10)
    assert len(recent) == 4
    trend = store.get_hourly_trend(source_id="bkt-1")
    assert len(trend) == 1
    assert trend[0]["samples"] == 4

    pred = store.predict_short_term(source_id="bkt-1", weather_modifier=0.3)
    assert pred["available"] is True
    assert pred["trend"] == "meningkat"
    assert pred["predicted_status"] in {"Padat", "Macet"}


def test_lightweight_tracker_unique_and_motion() -> None:
    tracker = LightweightTracker(iou_threshold=0.2, max_missed=3)
    det_f1 = [
        SimpleNamespace(class_name="car", bbox=(10, 10, 60, 60)),
        SimpleNamespace(class_name="motorcycle", bbox=(100, 100, 130, 140)),
    ]
    det_f2 = [
        SimpleNamespace(class_name="car", bbox=(18, 10, 68, 60)),
        SimpleNamespace(class_name="motorcycle", bbox=(105, 100, 135, 140)),
    ]
    s1 = tracker.update(det_f1, timestamp=1.0)
    assert s1["unique_vehicles_total"] == 2
    assert s1["motion_state"] == "Belum Cukup Frame"

    s2 = tracker.update(det_f2, timestamp=1.5)
    # Same 2 vehicles moved slightly -> unique count stays 2, not 4!
    assert s2["unique_vehicles_total"] == 2
    assert s2["active_tracks"] == 2
    assert s2["avg_speed_px_s"] > 0.0

    tracker.reset()
    assert tracker.get_stats()["unique_vehicles_total"] == 0


def test_xai_heatmap_shape_and_effect() -> None:
    frame = np.zeros((240, 320, 3), dtype=np.uint8)
    dets = [
        SimpleNamespace(class_name="car", bbox=(50, 60, 140, 130)),
        SimpleNamespace(class_name="bus", bbox=(180, 80, 290, 170)),
    ]
    out = generate_density_heatmap(frame, dets, alpha=0.5)
    assert out.shape == frame.shape
    assert out.dtype == np.uint8
    assert out.sum() > 0


def test_camera_calibration_and_matching() -> None:
    assert get_thresholds_for_source("Balaikota - Bundaran")["profile"] == "area_publik"
    assert get_thresholds_for_source("Simpang Pasar Banto")["profile"] == "simpang_pasar"

    xai = analyze_traffic_state(
        counts_by_class={"car": 4, "motorcycle": 2},
        total_detections=6,
        is_streaming=True,
        source_name="Balaikota - Bundaran",
        analysis_mode="snapshot",
    )
    assert xai["calibration_profile"] == "area_publik"
    assert xai["status"] == "Padat"

    sources = [
        SimpleNamespace(id="diskominfo-bukittinggi-portal", name="CCTV Kota Bukittinggi (Diskominfo)", city="Kota Bukittinggi", notes="", resolved_stream_url=None),
        SimpleNamespace(id="bkt-1-d1", name="Simpang Pasar Banto [D1]", city="Kota Bukittinggi", notes="", resolved_stream_url="https://example.com/s.m3u8"),
    ]
    matched = find_matching_sources("apakah jalan bukittinggi rame ?", sources)
    assert len(matched) == 1
    assert matched[0].id == "bkt-1-d1"


def test_ollama_offline_fallback() -> None:
    import asyncio

    client = LocalOllamaClient(host="http://127.0.0.1:59999", timeout_sec=0.5)
    st = asyncio.run(client.get_status())
    assert st["available"] is False

    res = asyncio.run(
        client.rewrite_human_narrative(
            question="Apakah ramai?",
            facts_context="0 mobil",
            fallback_narrative="Suasana lengang.",
        )
    )
    assert res["used_ollama"] is False
    assert res["text"] == "Suasana lengang."


def test_new_api_endpoints_smoke() -> None:
    app = create_app()
    with TestClient(app) as client:
        ol = client.get("/api/ollama/status")
        assert ol.status_code == 200
        assert "available" in ol.json()

        hist = client.get("/api/history")
        assert hist.status_code == 200
        assert "observations" in hist.json()
        assert "hourly_trend" in hist.json()

        st = client.get("/api/status")
        assert st.status_code == 200
        assert "tracker_stats" in st.json()
