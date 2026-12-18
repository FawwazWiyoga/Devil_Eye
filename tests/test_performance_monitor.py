"""Tests for PerformanceMonitor CSV and JSON experiment export."""

import json
from pathlib import Path

from core.performance_monitor import PerformanceMonitor


def test_performance_monitor_records_and_exports(tmp_path: Path) -> None:
    monitor = PerformanceMonitor()
    snap = monitor.record_frame(
        source_video_fps=25.0,
        frame_retrieval_latency_ms=3.2,
        inference_latency_ms=42.5,
        total_processing_latency_ms=46.0,
        frame_width=640,
        frame_height=480,
        stream_uptime_sec=12.4,
        total_detections=3,
        counts_by_class={"car": 2, "motorcycle": 1},
    )

    assert snap.frame_width == 640
    assert snap.frame_height == 480
    assert snap.source_video_fps == 25.0
    assert snap.model_inference_fps > 0.0

    csv_path = monitor.export_csv(tmp_path / "metrics.csv")
    assert csv_path is not None and csv_path.exists()
    csv_text = csv_path.read_text(encoding="utf-8")
    assert "processing_fps" in csv_text
    assert "count_car" in csv_text

    json_path = monitor.export_experiment_log(
        output_dir=tmp_path,
        experiment_id="test_exp",
        model_name="yolo11n.pt",
        configuration={"confidence_threshold": 0.5},
        source_type="video_file",
    )
    assert json_path is not None and json_path.exists()
    payload = json.loads(json_path.read_text(encoding="utf-8"))
    assert payload["experiment_id"] == "test_exp"
    assert payload["samples_recorded"] == 1
