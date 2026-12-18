"""Stream connection management and diagnostics for webcam, local video, and authorized streams."""

from __future__ import annotations

import os
import time
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

import cv2
import numpy as np

from config.sources import SourceType, VideoSourceConfig
from core.stream_resolver import resolve_public_stream_url
from utils.logger import get_logger, sanitize_url
from utils.validators import (
    validate_stream_url,
    validate_video_file,
    validate_webcam_index,
)

logger = get_logger("stream_manager")


class ConnectionStatus(str, Enum):
    """Explicit stream connection states required by the specification."""

    CONNECTED = "Connected"
    CONNECTING = "Connecting"
    STREAM_UNAVAILABLE = "Stream unavailable"
    INVALID_SOURCE = "Invalid source"
    CONNECTION_TIMEOUT = "Connection timeout"
    STREAM_INTERRUPTED = "Stream interrupted"
    DISCONNECTED = "Disconnected"


@dataclass
class StreamDiagnostics:
    """Diagnostic telemetry for the active or last stream session."""

    source_type: str = "none"
    source_label: str = ""
    status: ConnectionStatus = ConnectionStatus.DISCONNECTED
    connection_time_ms: float = 0.0
    frame_width: int = 0
    frame_height: int = 0
    approximate_fps: float = 0.0
    frame_retrieval_latency_ms: float = 0.0
    reconnection_attempts: int = 0
    total_connection_duration_sec: float = 0.0
    last_error: str = ""
    _connected_since: Optional[float] = field(default=None, repr=False)

    def update_uptime(self) -> None:
        if self._connected_since is not None and self.status == ConnectionStatus.CONNECTED:
            self.total_connection_duration_sec = max(
                0.0, time.perf_counter() - self._connected_since
            )

    def to_dict(self) -> Dict[str, Any]:
        self.update_uptime()
        return {
            "source_type": self.source_type,
            "source_label": self.source_label,
            "status": self.status.value,
            "connection_time_ms": round(self.connection_time_ms, 2),
            "frame_width": self.frame_width,
            "frame_height": self.frame_height,
            "approximate_fps": round(self.approximate_fps, 2),
            "frame_retrieval_latency_ms": round(self.frame_retrieval_latency_ms, 2),
            "reconnection_attempts": self.reconnection_attempts,
            "total_connection_duration_sec": round(self.total_connection_duration_sec, 2),
            "last_error": self.last_error,
        }


class StreamManager:
    """Unified interface for connecting to and reading from video sources."""

    def __init__(
        self,
        connect_timeout_sec: float = 10.0,
        read_timeout_sec: float = 5.0,
        max_reconnect_attempts: int = 5,
        reconnect_backoff_sec: float = 1.5,
        loop_video_file: bool = True,
    ) -> None:
        self.connect_timeout_sec = connect_timeout_sec
        self.read_timeout_sec = read_timeout_sec
        self.max_reconnect_attempts = max_reconnect_attempts
        self.reconnect_backoff_sec = reconnect_backoff_sec
        self.loop_video_file = loop_video_file

        self._cap: Optional[cv2.VideoCapture] = None
        self._source: Optional[VideoSourceConfig] = None
        self._diagnostics = StreamDiagnostics()
        self._consecutive_failures = 0
        self._initial_frame: Optional[np.ndarray] = None

    @property
    def status(self) -> ConnectionStatus:
        return self._diagnostics.status

    @property
    def diagnostics(self) -> StreamDiagnostics:
        self._diagnostics.update_uptime()
        return self._diagnostics

    def _normalize_source(
        self, source: VideoSourceConfig | str | int
    ) -> VideoSourceConfig:
        if isinstance(source, VideoSourceConfig):
            return source
        if isinstance(source, int) or (isinstance(source, str) and source.strip().isdigit()):
            idx = int(source)
            return VideoSourceConfig(
                source_type=SourceType.WEBCAM,
                value=idx,
                label=f"Webcam #{idx}",
            )
        text = str(source).strip()
        if "://" in text:
            return VideoSourceConfig(
                source_type=SourceType.STREAM_URL,
                value=text,
                label=sanitize_url(text),
            )
        return VideoSourceConfig(
            source_type=SourceType.VIDEO_FILE,
            value=text,
            label=Path(text).name if text else "video_file",
        )

    def _validate_source(self, cfg: VideoSourceConfig) -> Tuple[bool, str]:
        if cfg.source_type == SourceType.WEBCAM:
            res = validate_webcam_index(cfg.value)
            return res.is_valid, res.reason
        if cfg.source_type == SourceType.VIDEO_FILE:
            res = validate_video_file(str(cfg.value))
            return res.is_valid, res.reason
        if cfg.source_type == SourceType.STREAM_URL:
            res = validate_stream_url(str(cfg.value))
            return res.is_valid, res.reason
        return False, f"Unsupported source type: {cfg.source_type}"

    def _open_capture(self, cfg: VideoSourceConfig) -> Optional[cv2.VideoCapture]:
        if cfg.source_type == SourceType.WEBCAM:
            idx = int(cfg.value)
            # Prefer DirectShow on Windows for lower webcam startup latency, fallback to ANY
            cap = cv2.VideoCapture(idx, cv2.CAP_DSHOW)
            if not cap.isOpened():
                cap.release()
                cap = cv2.VideoCapture(idx)
            return cap

        if cfg.source_type == SourceType.VIDEO_FILE:
            return cv2.VideoCapture(str(cfg.value))

        if cfg.source_type == SourceType.STREAM_URL:
            timeout_us = int(self.connect_timeout_sec * 1_000_000)
            os.environ["OPENCV_FFMPEG_CAPTURE_OPTIONS"] = (
                f"rtsp_transport;tcp|stimeout;{timeout_us}|rw_timeout;{timeout_us}"
            )
            return cv2.VideoCapture(str(cfg.value), cv2.CAP_FFMPEG)

        return None

    def connect(self, source: VideoSourceConfig | str | int) -> bool:
        """Connect to the specified video source and collect initial diagnostics."""
        self.release()
        cfg = self._normalize_source(source)
        self._source = cfg
        self._consecutive_failures = 0

        safe_label = (
            sanitize_url(str(cfg.value))
            if cfg.source_type == SourceType.STREAM_URL
            else (cfg.label or str(cfg.value))
        )
        self._diagnostics = StreamDiagnostics(
            source_type=cfg.source_type.value,
            source_label=safe_label,
            status=ConnectionStatus.CONNECTING,
        )

        is_valid, reason = self._validate_source(cfg)
        if not is_valid:
            self._diagnostics.status = ConnectionStatus.INVALID_SOURCE
            self._diagnostics.last_error = reason
            logger.warning("Invalid source (%s): %s", cfg.source_type.value, reason)
            return False

        if cfg.source_type == SourceType.STREAM_URL:
            res = resolve_public_stream_url(
                str(cfg.value), timeout_sec=self.connect_timeout_sec
            )
            if res.was_webpage and res.resolved_url is None:
                self._diagnostics.status = ConnectionStatus.STREAM_UNAVAILABLE
                self._diagnostics.last_error = res.message
                logger.warning("Webpage stream resolution failed: %s", res.message)
                return False
            if res.was_webpage and res.resolved_url:
                cfg = VideoSourceConfig(
                    source_type=SourceType.STREAM_URL,
                    value=res.resolved_url,
                    label=sanitize_url(res.resolved_url),
                )
                self._source = cfg
                safe_label = cfg.label
                self._diagnostics.source_label = safe_label

        logger.info("Connecting to %s (%s)...", cfg.source_type.value, safe_label)
        t0 = time.perf_counter()

        try:
            cap = self._open_capture(cfg)
        except Exception as exc:
            elapsed_ms = (time.perf_counter() - t0) * 1000.0
            self._diagnostics.connection_time_ms = elapsed_ms
            self._diagnostics.status = ConnectionStatus.STREAM_UNAVAILABLE
            self._diagnostics.last_error = str(exc)
            logger.error("Exception opening capture: %s", exc)
            return False

        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        self._diagnostics.connection_time_ms = elapsed_ms

        if cap is None or not cap.isOpened():
            if cap is not None:
                cap.release()
            if elapsed_ms >= self.connect_timeout_sec * 1000.0 * 0.9:
                self._diagnostics.status = ConnectionStatus.CONNECTION_TIMEOUT
                self._diagnostics.last_error = (
                    f"Connection timed out after {elapsed_ms:.0f} ms."
                )
            else:
                self._diagnostics.status = ConnectionStatus.STREAM_UNAVAILABLE
                self._diagnostics.last_error = (
                    "Unable to open video source. Verify device, file, or direct stream URL."
                )
            logger.error(
                "Failed to connect (%s): %s",
                self._diagnostics.status.value,
                self._diagnostics.last_error,
            )
            return False

        # Minimize internal OpenCV buffer to prioritize low latency
        try:
            cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
        except Exception:
            pass

        # Read one verification frame to confirm actual frame delivery
        read_t0 = time.perf_counter()
        ok, frame = cap.read()
        read_ms = (time.perf_counter() - read_t0) * 1000.0

        if not ok or frame is None:
            cap.release()
            self._diagnostics.status = ConnectionStatus.STREAM_UNAVAILABLE
            self._diagnostics.last_error = "Source opened but returned no initial frame."
            logger.error(self._diagnostics.last_error)
            return False

        self._cap = cap
        self._initial_frame = frame.copy()
        h, w = frame.shape[:2]
        fps = float(cap.get(cv2.CAP_PROP_FPS) or 0.0)
        if fps <= 0.0 or fps > 240.0:
            fps = 0.0

        self._diagnostics.frame_width = int(w)
        self._diagnostics.frame_height = int(h)
        self._diagnostics.approximate_fps = fps
        self._diagnostics.frame_retrieval_latency_ms = read_ms
        self._diagnostics.status = ConnectionStatus.CONNECTED
        self._diagnostics.last_error = ""
        self._diagnostics._connected_since = time.perf_counter()

        logger.info(
            "Connected to %s | %dx%d @ %.1f FPS | connect=%.1f ms",
            safe_label,
            w,
            h,
            fps,
            elapsed_ms,
        )
        return True

    def consume_initial_frame(self) -> Optional[np.ndarray]:
        """Return and clear the verification frame captured during connect()."""
        frame = self._initial_frame
        self._initial_frame = None
        return frame

    def read(self) -> Tuple[bool, Optional[np.ndarray]]:
        """Read the latest frame and update retrieval latency diagnostics."""
        if self._cap is None or not self._cap.isOpened():
            if self._diagnostics.status == ConnectionStatus.CONNECTED:
                self._diagnostics.status = ConnectionStatus.STREAM_INTERRUPTED
            return False, None

        t0 = time.perf_counter()
        ok, frame = self._cap.read()
        latency_ms = (time.perf_counter() - t0) * 1000.0

        if not ok or frame is None:
            # Handle looping for local video files if enabled
            if (
                self._source is not None
                and self._source.source_type == SourceType.VIDEO_FILE
                and self.loop_video_file
            ):
                self._cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
                ok_loop, frame_loop = self._cap.read()
                if ok_loop and frame_loop is not None:
                    self._consecutive_failures = 0
                    self._diagnostics.frame_retrieval_latency_ms = (
                        time.perf_counter() - t0
                    ) * 1000.0
                    self._diagnostics.update_uptime()
                    return True, frame_loop

            self._consecutive_failures += 1
            self._diagnostics.status = ConnectionStatus.STREAM_INTERRUPTED
            self._diagnostics.last_error = "Failed to retrieve frame from source."
            logger.warning(
                "Stream interrupted (consecutive failures=%d)",
                self._consecutive_failures,
            )
            return False, None

        self._consecutive_failures = 0
        self._diagnostics.frame_retrieval_latency_ms = latency_ms
        if self._diagnostics.status != ConnectionStatus.CONNECTED:
            self._diagnostics.status = ConnectionStatus.CONNECTED
        self._diagnostics.update_uptime()
        return True, frame

    def is_connected(self) -> bool:
        """Return True if the stream is currently open and in Connected state."""
        return (
            self._cap is not None
            and self._cap.isOpened()
            and self._diagnostics.status == ConnectionStatus.CONNECTED
        )

    def reconnect(self) -> bool:
        """Attempt controlled reconnection to the last configured source."""
        if self._source is None:
            self._diagnostics.status = ConnectionStatus.INVALID_SOURCE
            self._diagnostics.last_error = "No previous source to reconnect to."
            return False

        if self._diagnostics.reconnection_attempts >= self.max_reconnect_attempts:
            self._diagnostics.status = ConnectionStatus.STREAM_UNAVAILABLE
            self._diagnostics.last_error = (
                f"Max reconnection attempts ({self.max_reconnect_attempts}) reached."
            )
            logger.error(self._diagnostics.last_error)
            return False

        self._diagnostics.reconnection_attempts += 1
        attempt = self._diagnostics.reconnection_attempts
        logger.info(
            "Reconnection attempt %d/%d for %s...",
            attempt,
            self.max_reconnect_attempts,
            self._diagnostics.source_label,
        )
        time.sleep(min(self.reconnect_backoff_sec * attempt, 5.0))
        prev_attempts = self._diagnostics.reconnection_attempts
        ok = self.connect(self._source)
        self._diagnostics.reconnection_attempts = prev_attempts
        return ok

    def release(self) -> None:
        """Release the underlying VideoCapture and mark status Disconnected."""
        if self._cap is not None:
            try:
                self._cap.release()
            except Exception as exc:
                logger.debug("Error releasing VideoCapture: %s", exc)
            finally:
                self._cap = None
        self._diagnostics.update_uptime()
        self._diagnostics._connected_since = None
        self._diagnostics.status = ConnectionStatus.DISCONNECTED
