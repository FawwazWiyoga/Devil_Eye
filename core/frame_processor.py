"""Real-time frame processing coordinator with controlled frame skipping."""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Optional

import numpy as np

from core.performance_monitor import PerformanceMonitor, PerformanceSnapshot
from core.stream_manager import StreamDiagnostics, StreamManager
from core.video_reader import VideoReader
from detection.detector import BaseDetector, DetectionResult
from detection.vehicle_counter import FrameCountSummary, VehicleCounter


@dataclass
class ProcessedFrameOutput:
    """Bundled output of one processing cycle for dashboard or CLI consumption."""

    frame_bgr: np.ndarray
    seq_id: int
    detection_enabled: bool
    detection_result: DetectionResult
    count_summary: FrameCountSummary
    performance: PerformanceSnapshot
    diagnostics: StreamDiagnostics
    was_inference_skipped: bool = False


class FrameProcessor:
    """Coordinates VideoReader, Detector, VehicleCounter, and PerformanceMonitor."""

    def __init__(
        self,
        stream_manager: StreamManager,
        video_reader: VideoReader,
        detector: BaseDetector,
        counter: VehicleCounter,
        performance_monitor: PerformanceMonitor,
    ) -> None:
        self.stream_manager = stream_manager
        self.video_reader = video_reader
        self.detector = detector
        self.counter = counter
        self.performance_monitor = performance_monitor

        self._last_seq: int = -1
        self._processed_counter: int = 0
        self._last_detection_result = DetectionResult()
        self._last_count_summary = FrameCountSummary()

    def reset(self) -> None:
        self._last_seq = -1
        self._processed_counter = 0
        self._last_detection_result = DetectionResult()
        self._last_count_summary = FrameCountSummary()

    def process_latest(
        self,
        detection_enabled: bool = True,
        confidence_threshold: float = 0.50,
        iou_threshold: float = 0.45,
        input_resolution: int = 640,
        frame_interval: int = 1,
    ) -> Optional[ProcessedFrameOutput]:
        """Fetch the latest captured frame, optionally run inference, and record metrics."""
        is_new, frame, seq_id, _ = self.video_reader.get_latest_frame(self._last_seq)
        if not is_new or frame is None:
            return None

        self._last_seq = seq_id
        self._processed_counter += 1
        interval = max(1, int(frame_interval))

        t_start = time.perf_counter()
        was_skipped = False

        if not detection_enabled:
            det_result = DetectionResult()
            count_summary = self.counter.count([])
            display_frame = frame
            self._last_detection_result = det_result
            self._last_count_summary = count_summary
        elif (self._processed_counter - 1) % interval == 0:
            det_result = self.detector.detect(
                frame=frame,
                confidence=confidence_threshold,
                iou=iou_threshold,
                imgsz=input_resolution,
            )
            count_summary = self.counter.count(det_result.detections)
            display_frame = self.detector.draw_detections(frame, det_result.detections)
            self._last_detection_result = det_result
            self._last_count_summary = count_summary
        else:
            # Controlled frame skipping: reuse last detections on latest frame for low latency
            was_skipped = True
            det_result = DetectionResult(
                detections=self._last_detection_result.detections,
                inference_latency_ms=0.0,
                error=self._last_detection_result.error,
            )
            count_summary = self._last_count_summary
            display_frame = self.detector.draw_detections(
                frame, self._last_detection_result.detections
            )

        total_ms = (time.perf_counter() - t_start) * 1000.0
        diag = self.stream_manager.diagnostics
        h, w = frame.shape[:2]

        snap = self.performance_monitor.record_frame(
            source_video_fps=diag.approximate_fps,
            frame_retrieval_latency_ms=diag.frame_retrieval_latency_ms,
            inference_latency_ms=det_result.inference_latency_ms,
            total_processing_latency_ms=total_ms,
            frame_width=w,
            frame_height=h,
            stream_uptime_sec=diag.total_connection_duration_sec,
            total_detections=count_summary.total_detections_in_frame,
            counts_by_class=count_summary.counts_by_class,
        )

        return ProcessedFrameOutput(
            frame_bgr=display_frame,
            seq_id=seq_id,
            detection_enabled=detection_enabled,
            detection_result=det_result,
            count_summary=count_summary,
            performance=snap,
            diagnostics=diag,
            was_inference_skipped=was_skipped,
        )
