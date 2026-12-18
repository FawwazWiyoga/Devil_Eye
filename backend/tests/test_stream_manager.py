"""Tests for StreamManager, source validation, and credential redaction."""

from pathlib import Path

import cv2
import numpy as np

from backend.app.core.stream_manager import SourceInputType, StreamManager, VideoSourceInput
from backend.app.models import SourceStatusEnum
from backend.app.utils.logger import sanitize_log_message, sanitize_url
from backend.app.utils.validators import classify_stream_protocol, validate_stream_url


def _create_sample_video(path: Path, frames: int = 8, width: int = 320, height: int = 240) -> Path:
    fourcc = cv2.VideoWriter_fourcc(*"mp4v")
    writer = cv2.VideoWriter(str(path), fourcc, 15.0, (width, height))
    assert writer.isOpened()
    for _ in range(frames):
        writer.write(np.zeros((height, width, 3), dtype=np.uint8))
    writer.release()
    return path


def test_sanitize_url_and_logs() -> None:
    raw = "rtsp://admin:supersecret@192.168.1.10:554/stream1?token=xyz123&channel=1"
    cleaned = sanitize_url(raw)
    assert "supersecret" not in cleaned
    assert "xyz123" not in cleaned
    assert "token=REDACTED" in cleaned

    cleaned_msg = sanitize_log_message(f"Connecting to {raw}")
    assert "supersecret" not in cleaned_msg


def test_stream_url_classification() -> None:
    assert classify_stream_protocol("rtsp://example.com/live") == "rtsp"
    assert classify_stream_protocol("https://example.com/live/playlist.m3u8") == "hls"
    assert classify_stream_protocol("http://example.com/video.mjpg") == "mjpeg"
    assert not validate_stream_url("ftp://example.com/stream").is_valid


def test_invalid_sources_and_local_video_lifecycle(tmp_path: Path) -> None:
    mgr = StreamManager(loop_video_file=True)
    assert not mgr.connect(VideoSourceInput(SourceInputType.WEBCAM, -1))
    assert mgr.status == SourceStatusEnum.INVALID_SOURCE

    vid = _create_sample_video(tmp_path / "sample.mp4")
    assert mgr.connect(VideoSourceInput(SourceInputType.VIDEO_FILE, str(vid)))
    assert mgr.is_connected()
    assert mgr.status == SourceStatusEnum.CONNECTED

    ok, frame = mgr.read()
    assert ok and frame is not None and frame.shape == (240, 320, 3)

    mgr.release()
    assert not mgr.is_connected()
    assert mgr.status == SourceStatusEnum.DISCONNECTED
