"""Low-latency continuous video reader with latest-frame-only buffering."""

from __future__ import annotations

import threading
import time
from typing import Optional, Tuple

import numpy as np

from backend.app.core.stream_manager import StreamManager
from backend.app.models import SourceStatusEnum
from backend.app.utils.logger import get_logger

logger = get_logger("video_reader")


class VideoReader:
    """Continuously reads frames on a background thread without queue buildup."""

    def __init__(
        self,
        stream_manager: StreamManager,
        auto_reconnect: bool = True,
        max_consecutive_failures: int = 5,
    ) -> None:
        self.stream_manager = stream_manager
        self.auto_reconnect = auto_reconnect
        self.max_consecutive_failures = max_consecutive_failures

        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None

        self._latest_frame: Optional[np.ndarray] = None
        self._latest_seq: int = 0
        self._latest_timestamp: float = 0.0
        self._frames_captured: int = 0
        self._running: bool = False

    @property
    def is_running(self) -> bool:
        return self._running and self._thread is not None and self._thread.is_alive()

    @property
    def frames_captured(self) -> int:
        with self._lock:
            return self._frames_captured

    def start(self) -> bool:
        if self.is_running:
            return True
        if not self.stream_manager.is_connected():
            logger.warning("Cannot start VideoReader: stream is not connected.")
            return False

        initial = self.stream_manager.consume_initial_frame()
        if initial is not None:
            with self._lock:
                self._latest_frame = initial
                self._latest_seq += 1
                self._latest_timestamp = time.perf_counter()
                self._frames_captured += 1

        self._stop_event.clear()
        self._running = True
        self._thread = threading.Thread(
            target=self._capture_loop, name="VideoReaderThread", daemon=True
        )
        self._thread.start()
        logger.info("VideoReader background capture started.")
        return True

    def _capture_loop(self) -> None:
        failures = 0
        while not self._stop_event.is_set():
            t_read_start = time.perf_counter()
            ok, frame = self.stream_manager.read()
            if ok and frame is not None:
                failures = 0
                now = time.perf_counter()
                with self._lock:
                    self._latest_frame = frame
                    self._latest_seq += 1
                    self._latest_timestamp = now
                    self._frames_captured += 1

                # Pace buffered video/HLS segment reads to source FPS so .ts chunks
                # play smoothly instead of draining all frames in a burst and stalling.
                diag = self.stream_manager.diagnostics
                if diag.approximate_fps > 0.0 and diag.source_type == "stream_url":
                    target_dt = min(0.90 / diag.approximate_fps, 0.18)
                    elapsed = time.perf_counter() - t_read_start
                    if elapsed < target_dt:
                        time.sleep(target_dt - elapsed)
            else:
                failures += 1
                if self._stop_event.is_set():
                    break
                if self.auto_reconnect and failures >= self.max_consecutive_failures:
                    logger.warning(
                        "Consecutive read failures (%d). Attempting controlled reconnect...",
                        failures,
                    )
                    if self.stream_manager.reconnect():
                        failures = 0
                    else:
                        if (
                            self.stream_manager.status
                            == SourceStatusEnum.STREAM_UNAVAILABLE
                        ):
                            logger.error(
                                "Stopping VideoReader: stream unavailable after reconnect attempts."
                            )
                            break
                        time.sleep(0.5)
                else:
                    time.sleep(0.02)

        self._running = False
        logger.info("VideoReader capture loop exited.")

    def get_latest_frame(
        self, last_seen_seq: int = -1
    ) -> Tuple[bool, Optional[np.ndarray], int, float]:
        with self._lock:
            if self._latest_frame is None or self._latest_seq == last_seen_seq:
                return False, None, self._latest_seq, self._latest_timestamp
            return (
                True,
                self._latest_frame.copy(),
                self._latest_seq,
                self._latest_timestamp,
            )

    def stop(self) -> None:
        self._stop_event.set()
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=2.0)
        self._thread = None
        self._running = False
        with self._lock:
            self._latest_frame = None
        logger.info("VideoReader stopped.")
