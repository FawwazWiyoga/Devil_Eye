"""Tests for lightweight Qwen3-VL-8B-Instruct engine, temporal sampling, and memory."""

import asyncio

import numpy as np
from fastapi.testclient import TestClient

from backend.app.core.vlm_engine import (
    Qwen3VLEngine,
    SessionMemory,
    encode_compact_frame,
    sample_temporal_frames,
)
from backend.app.main import create_app


def test_sample_temporal_frames_picks_evenly() -> None:
    frames = [np.full((60, 80, 3), i, dtype=np.uint8) for i in range(9)]
    sampled = sample_temporal_frames(frames, max_frames=3)
    assert len(sampled) == 3
    assert int(sampled[0][0, 0, 0]) == 0
    assert int(sampled[1][0, 0, 0]) == 4
    assert int(sampled[2][0, 0, 0]) == 8


def test_encode_compact_frame_resizes_down() -> None:
    big = np.zeros((1080, 1920, 3), dtype=np.uint8)
    b64 = encode_compact_frame(big, max_width=512, jpeg_quality=68)
    assert b64 is not None
    assert len(b64) < 30000  # Very lightweight payload for fast VLM transport


def test_session_memory_bounds_history() -> None:
    mem = SessionMemory(max_sessions=2, max_turns=2)
    for i in range(4):
        mem.append("s1", "user", f"q{i}")
        mem.append("s1", "assistant", f"a{i}")
    hist = mem.get_history("s1")
    assert len(hist) == 4  # 2 turns * 2 roles
    assert hist[-1]["content"] == "a3"

    mem.clear("s1")
    assert mem.get_history("s1") == []


def test_vlm_engine_offline_fallback_and_cache() -> None:
    engine = Qwen3VLEngine(
        ollama_host="http://127.0.0.1:59998",
        api_base="",
        timeout_sec=0.5,
    )
    st = asyncio.run(engine.get_status())
    assert st["available"] is False
    assert st["target_model"] == "Qwen3-VL-8B-Instruct"
    assert "temporal_understanding" in st["capabilities"]

    r1 = asyncio.run(
        engine.analyze_with_vlm(
            question="Bagaimana kondisi jalan?",
            facts_context="0 mobil",
            fallback_narrative="Suasana lengang.",
            frames_b64=["abc"],
            session_id="test-s",
        )
    )
    assert r1["used_vlm"] is False
    assert r1["text"] == "Suasana lengang."

    r2 = asyncio.run(
        engine.analyze_with_vlm(
            question="Bagaimana kondisi jalan?",
            facts_context="0 mobil",
            fallback_narrative="Suasana lengang.",
            frames_b64=["abc"],
            session_id="test-s",
        )
    )
    assert r2.get("cached") is True


def test_vlm_status_and_memory_clear_endpoints() -> None:
    app = create_app()
    with TestClient(app) as client:
        vs = client.get("/api/vlm/status")
        assert vs.status_code == 200
        body = vs.json()
        assert body["target_model"] == "Qwen3-VL-8B-Instruct"
        assert "context_retention" in body["capabilities"]
        assert body["optimization"]["offloaded_inference"] is True

        clr = client.post("/api/ai/memory/clear?session_id=smoke-1")
        assert clr.status_code == 200
        assert clr.json()["cleared"] is True
