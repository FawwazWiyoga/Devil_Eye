"""Performance measurement, system telemetry, and CSV/JSON experiment logging."""

from __future__ import annotations

import csv
import json
import time
from collections import deque
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Deque, Dict, List, Optional

import psutil

from backend.app.utils.logger import get_logger

logger = get_logger("performance_monitor")


@dataclass
class PerformanceSnapshot:
    """Single timestamped performance measurement."""

    timestamp_iso: str
    source_video_fps: float
    processing_fps: float
    average_processing_fps: float
    model_inference_fps: float
    inference_latency_ms: float
    frame_retrieval_latency_ms: float
    total_processing_latency_ms: float
    cpu_percent: float
    ram_used_mb: float
    ram_percent: float
    frame_width: int
    frame_height: int
    stream_uptime_sec: float
    total_detections: int
    counts_by_class: Dict[str, int]

    def to_flat_dict(self) -> Dict[str, Any]:
        data = asdict(self)
        counts = data.pop("counts_by_class", {})
        for cls_name, cnt in counts.items():
            data[f"count_{cls_name}"] = cnt
        return data

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


class PerformanceMonitor:
    """Tracks real-time FPS, latency, CPU/RAM usage, and exports experiment logs."""

    def __init__(self, window_size: int = 30, max_history: int = 2000) -> None:
        self._window_size = max(1, window_size)
        self._process_times: Deque[float] = deque(maxlen=self._window_size)
        self._history: List[PerformanceSnapshot] = []
        self._max_history = max_history

        self._session_start: float = time.perf_counter()
        self._frames_processed: int = 0
        self._last_frame_time: Optional[float] = None
        self._process = psutil.Process()
        psutil.cpu_percent(interval=None)
        self._process.cpu_percent(interval=None)

    def reset(self) -> None:
        self._process_times.clear()
        self._history.clear()
        self._session_start = time.perf_counter()
        self._frames_processed = 0
        self._last_frame_time = None

    def record_frame(
        self,
        source_video_fps: float,
        frame_retrieval_latency_ms: float,
        inference_latency_ms: float,
        total_processing_latency_ms: float,
        frame_width: int,
        frame_height: int,
        stream_uptime_sec: float,
        total_detections: int = 0,
        counts_by_class: Optional[Dict[str, int]] = None,
    ) -> PerformanceSnapshot:
        now = time.perf_counter()
        self._frames_processed += 1

        if self._last_frame_time is not None:
            dt = max(1e-6, now - self._last_frame_time)
            self._process_times.append(dt)
        self._last_frame_time = now

        if self._process_times:
            avg_dt = sum(self._process_times) / len(self._process_times)
            current_fps = 1.0 / avg_dt if avg_dt > 0 else 0.0
        else:
            current_fps = (
                1000.0 / total_processing_latency_ms
                if total_processing_latency_ms > 0
                else 0.0
            )

        elapsed_total = max(1e-6, now - self._session_start)
        avg_fps = self._frames_processed / elapsed_total
        inference_fps = (
            1000.0 / inference_latency_ms if inference_latency_ms > 0.0 else 0.0
        )

        cpu_pct = float(psutil.cpu_percent(interval=None))
        mem_info = self._process.memory_info()
        ram_mb = mem_info.rss / (1024.0 * 1024.0)
        ram_pct = float(psutil.virtual_memory().percent)

        snap = PerformanceSnapshot(
            timestamp_iso=datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
            source_video_fps=round(source_video_fps, 2),
            processing_fps=round(current_fps, 2),
            average_processing_fps=round(avg_fps, 2),
            model_inference_fps=round(inference_fps, 2),
            inference_latency_ms=round(inference_latency_ms, 2),
            frame_retrieval_latency_ms=round(frame_retrieval_latency_ms, 2),
            total_processing_latency_ms=round(total_processing_latency_ms, 2),
            cpu_percent=round(cpu_pct, 1),
            ram_used_mb=round(ram_mb, 1),
            ram_percent=round(ram_pct, 1),
            frame_width=int(frame_width),
            frame_height=int(frame_height),
            stream_uptime_sec=round(stream_uptime_sec, 2),
            total_detections=int(total_detections),
            counts_by_class=dict(counts_by_class or {}),
        )

        if len(self._history) >= self._max_history:
            self._history.pop(0)
        self._history.append(snap)
        return snap

    @property
    def history(self) -> List[PerformanceSnapshot]:
        return list(self._history)

    @property
    def latest(self) -> Optional[PerformanceSnapshot]:
        return self._history[-1] if self._history else None

    def export_csv(self, output_path: Path) -> Optional[Path]:
        if not self._history:
            logger.warning("No performance metrics recorded to export.")
            return None

        output_path.parent.mkdir(parents=True, exist_ok=True)
        rows = [snap.to_flat_dict() for snap in self._history]
        fieldnames: List[str] = []
        for row in rows:
            for key in row.keys():
                if key not in fieldnames:
                    fieldnames.append(key)

        with output_path.open("w", newline="", encoding="utf-8") as fh:
            writer = csv.DictWriter(fh, fieldnames=fieldnames)
            writer.writeheader()
            writer.writerows(rows)

        logger.info("Exported %d performance rows to %s", len(rows), output_path)
        return output_path

    def export_experiment_log(
        self,
        output_dir: Path,
        experiment_id: str,
        model_name: str,
        configuration: Dict[str, Any],
        source_type: str,
        source_id: Optional[str] = None,
        resolver_status: Optional[str] = None,
        registry_success_rate_pct: Optional[float] = None,
    ) -> Optional[Path]:
        if not self._history:
            logger.warning("No performance history available for experiment log.")
            return None

        output_dir.mkdir(parents=True, exist_ok=True)
        avg_proc_fps = sum(s.processing_fps for s in self._history) / len(self._history)
        avg_inf_ms = sum(s.inference_latency_ms for s in self._history) / len(
            self._history
        )
        avg_ret_ms = sum(s.frame_retrieval_latency_ms for s in self._history) / len(
            self._history
        )
        latest = self._history[-1]

        payload = {
            "experiment_id": experiment_id,
            "datetime_utc": datetime.now(timezone.utc).isoformat(),
            "model_name": model_name,
            "configuration": configuration,
            "source_type": source_type,
            "source_id": source_id,
            "resolver_status_at_experiment": resolver_status,
            "registry_resolver_success_rate_pct": registry_success_rate_pct,
            "samples_recorded": len(self._history),
            "processing_performance": {
                "mean_processing_fps": round(avg_proc_fps, 2),
                "mean_inference_latency_ms": round(avg_inf_ms, 2),
                "mean_frame_retrieval_latency_ms": round(avg_ret_ms, 2),
                "latest_cpu_percent": latest.cpu_percent,
                "latest_ram_used_mb": latest.ram_used_mb,
                "resolution": f"{latest.frame_width}x{latest.frame_height}",
                "stream_uptime_sec": latest.stream_uptime_sec,
            },
            "latest_detection_results": {
                "total_detections_in_frame": latest.total_detections,
                "counts_by_class": latest.counts_by_class,
                "note": "Per-frame detection counts; not unique tracked vehicle counts.",
            },
        }

        out_path = output_dir / f"experiment_{experiment_id}.json"
        out_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        logger.info("Saved experiment log to %s", out_path)
        return out_path
