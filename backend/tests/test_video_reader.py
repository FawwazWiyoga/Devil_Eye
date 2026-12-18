"""Tests for continuous VideoReader and FrameProcessor."""

import time
from pathlib import Path
from typing import List

import cv2
import numpy as np

from backend.app.core.frame_processor import FrameProcessor
from backend.app.core.performance_monitor import PerformanceMonitor
from backend.app.core.stream_manager import SourceInputType, StreamManager, VideoSourceInput
from backend.app.core.video_reader import VideoReader
from backend.app.detection.detector import BaseDetector, DetectionItem, DetectionResult
from backend.app.detection.vehicle_counter import VehicleCounter


class _DummyDetector(BaseDetector):
    def __init__(self) -> None:
        self.calls = 0

    def detect(
        self, frame: np.ndarray, confidence: float = 0.50, iou: float = 0.45, imgsz: int = 640
    ) -> DetectionResult:
        self.calls += 1
        return DetectionResult(
            detections=[DetectionItem(2, "car", 0.88, (10, 10, 80, 80))],
            inference_latency_ms=4.5,
        )

    def draw_detections(self, frame: np.ndarray, detections: List[DetectionItem]) -> np.ndarray:
        return frame.copy()


def _make_video(path: Path) -> Path:
    fourcc = cv2.VideoWriter_fourcc(*"mp4v")
    writer = cv2.VideoWriter(str(path), fourcc, 20.0, (160, 120))
    for _ in range(12):
        writer.write(np.zeros((120, 160, 3), dtype=np.uint8))
    writer.release()
    return path


def test_video_reader_and_frame_processor_interval(tmp_path: Path) -> None:
    vid = _make_video(tmp_path / "loop.mp4")
    mgr = StreamManager(loop_video_file=True)
    assert mgr.connect(VideoSourceInput(SourceInputType.VIDEO_FILE, str(vid)))

    reader = VideoReader(mgr, auto_reconnect=False)
    assert reader.start()

    deadline = time.time() + 3.0
    while reader.frames_captured == 0 and time.time() < deadline:
        time.sleep(0.02)
    assert reader.frames_captured > 0

    detector = _DummyDetector()
    processor = FrameProcessor(mgr, reader, detector, VehicleCounter(), PerformanceMonitor())

    out1 = processor.process_latest(detection_enabled=True, frame_interval=2)
    assert out1 is not None
    assert not out1.was_inference_skipped
    assert out1.count_summary.counts_by_class["car"] == 1

    deadline = time.time() + 2.0
    out2 = None
    while time.time() < deadline:
        out2 = processor.process_latest(detection_enabled=True, frame_interval=2)
        if out2 is not None:
            break
        time.sleep(0.02)

    assert out2 is not None and out2.was_inference_skipped
    assert detector.calls == 1

    reader.stop()
    mgr.release()
