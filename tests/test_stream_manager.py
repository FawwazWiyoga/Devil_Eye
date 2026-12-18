"""Tests for StreamManager, source validation, and credential redaction."""

from pathlib import Path

import cv2
import numpy as np

from config.sources import SourceType, VideoSourceConfig
from core.stream_manager import ConnectionStatus, StreamManager
from utils.logger import sanitize_log_message, sanitize_url
from utils.validators import classify_stream_protocol, validate_stream_url


def _create_sample_video(path: Path, frames: int = 10, width: int = 320, height: int = 240) -> Path:
    fourcc = cv2.VideoWriter_fourcc(*"mp4v")
    writer = cv2.VideoWriter(str(path), fourcc, 15.0, (width, height))
    assert writer.isOpened(), "Failed to create synthetic test video"
    for i in range(frames):
        frame = np.zeros((height, width, 3), dtype=np.uint8)
        cv2.putText(
            frame,
            f"F{i}",
            (20, 120),
            cv2.FONT_HERSHEY_SIMPLEX,
            1.0,
            (255, 255, 255),
            2,
        )
        writer.write(frame)
    writer.release()
    return path


def test_sanitize_url_and_logs() -> None:
    raw = "rtsp://admin:supersecret@192.168.1.10:554/stream1?token=xyz123&channel=1"
    cleaned = sanitize_url(raw)
    assert "supersecret" not in cleaned
    assert "xyz123" not in cleaned
    assert "***:***@192.168.1.10:554" in cleaned
    assert "token=REDACTED" in cleaned

    msg = f"Connecting to {raw} now"
    cleaned_msg = sanitize_log_message(msg)
    assert "supersecret" not in cleaned_msg
    assert "xyz123" not in cleaned_msg


def test_stream_url_classification() -> None:
    assert classify_stream_protocol("rtsp://example.com/live") == "rtsp"
    assert classify_stream_protocol("https://example.com/live/playlist.m3u8") == "hls"
    assert classify_stream_protocol("http://example.com/video.mjpg") == "mjpeg"
    assert (
        classify_stream_protocol(
            "https://atcsindonesia.com/cctv/solok-kota/cctv-simpang-surya-1-uq0676"
        )
        == "http_or_webpage"
    )
    res = validate_stream_url("ftp://example.com/stream")
    assert not res.is_valid


def test_invalid_sources_set_invalid_status(tmp_path: Path) -> None:
    mgr = StreamManager()

    assert not mgr.connect(VideoSourceConfig(SourceType.WEBCAM, -1))
    assert mgr.status == ConnectionStatus.INVALID_SOURCE

    missing = tmp_path / "does_not_exist.mp4"
    assert not mgr.connect(VideoSourceConfig(SourceType.VIDEO_FILE, str(missing)))
    assert mgr.status == ConnectionStatus.INVALID_SOURCE


def test_local_video_connect_read_diagnostics_and_release(tmp_path: Path) -> None:
    video_path = _create_sample_video(tmp_path / "sample.mp4", frames=8)
    mgr = StreamManager(loop_video_file=True)

    assert mgr.connect(VideoSourceConfig(SourceType.VIDEO_FILE, str(video_path)))
    assert mgr.is_connected()
    assert mgr.status == ConnectionStatus.CONNECTED

    ok, frame = mgr.read()
    assert ok
    assert frame is not None
    assert frame.shape == (240, 320, 3)

    diag = mgr.diagnostics.to_dict()
    assert diag["source_type"] == "video_file"
    assert diag["status"] == "Connected"
    assert diag["frame_width"] == 320
    assert diag["frame_height"] == 240
    assert diag["frame_retrieval_latency_ms"] >= 0.0

    mgr.release()
    assert not mgr.is_connected()
    assert mgr.status == ConnectionStatus.DISCONNECTED


def test_public_stream_resolver_extracts_embedded_m3u8(monkeypatch) -> None:
    from core import stream_resolver

    class _FakeResp:
        text = '<html><script>var src="https://cdn.example.com/live/cam1.m3u8?k=1";</script></html>'

        def raise_for_status(self) -> None:
            return None

    monkeypatch.setattr(stream_resolver.requests, "get", lambda *a, **kw: _FakeResp())
    res = stream_resolver.resolve_public_stream_url("https://example.com/cctv/cam1")
    assert res.was_webpage is True
    assert res.resolved_url == "https://cdn.example.com/live/cam1.m3u8?k=1"


def test_public_stream_resolver_reports_js_only_page_honestly(monkeypatch) -> None:
    from core import stream_resolver

    class _FakeResp:
        text = '<html><body><div id="player"></div></body></html>'

        def raise_for_status(self) -> None:
            return None

    monkeypatch.setattr(stream_resolver.requests, "get", lambda *a, **kw: _FakeResp())
    res = stream_resolver.resolve_public_stream_url("https://example.com/cctv/js-only")
    assert res.was_webpage is True
    assert res.resolved_url is None
    assert "JavaScript" in res.message
