"""Input and source validation helpers."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Tuple
from urllib.parse import urlparse

SUPPORTED_VIDEO_EXTENSIONS = {".mp4", ".avi", ".mkv", ".mov", ".wmv", ".webm", ".m4v"}
SUPPORTED_STREAM_SCHEMES = {"rtsp", "rtsps", "http", "https"}


@dataclass(frozen=True)
class ValidationResult:
    """Result of validating a video source input."""

    is_valid: bool
    reason: str
    detected_protocol: str = "unknown"


def validate_webcam_index(index: int | str) -> ValidationResult:
    """Validate that a webcam index is a non-negative integer."""
    try:
        idx = int(index)
    except (TypeError, ValueError):
        return ValidationResult(False, f"Invalid webcam index: {index!r}. Must be an integer >= 0.")
    if idx < 0:
        return ValidationResult(False, f"Invalid webcam index: {idx}. Must be >= 0.")
    return ValidationResult(True, "Valid webcam index.", detected_protocol="webcam")


def validate_video_file(file_path: str | Path) -> ValidationResult:
    """Validate that a local video file exists and has a supported extension."""
    if not file_path or not str(file_path).strip():
        return ValidationResult(False, "Video file path is empty.")
    path = Path(str(file_path).strip())
    if not path.exists():
        return ValidationResult(False, f"Video file not found: {path}")
    if not path.is_file():
        return ValidationResult(False, f"Path is not a file: {path}")
    ext = path.suffix.lower()
    if ext not in SUPPORTED_VIDEO_EXTENSIONS:
        return ValidationResult(
            False,
            f"Unsupported video extension '{ext}'. Supported: {', '.join(sorted(SUPPORTED_VIDEO_EXTENSIONS))}",
        )
    return ValidationResult(True, "Valid local video file.", detected_protocol="file")


def classify_stream_protocol(url: str) -> str:
    """Classify a stream URL into rtsp, hls, mjpeg_or_http, or webpage."""
    parsed = urlparse(url.strip())
    scheme = parsed.scheme.lower()
    path_lower = parsed.path.lower()

    if scheme in {"rtsp", "rtsps"}:
        return "rtsp"
    if path_lower.endswith(".m3u8") or "m3u8" in parsed.query.lower():
        return "hls"
    if path_lower.endswith(".mjpg") or path_lower.endswith(".mjpeg") or "mjpeg" in path_lower:
        return "mjpeg"
    if scheme in {"http", "https"}:
        # Heuristic: bare web page paths without stream extensions are likely HTML pages
        if path_lower.endswith((".html", ".htm", ".php")) or (
            not Path(path_lower).suffix and "stream" not in path_lower and "video" not in path_lower
        ):
            return "http_or_webpage"
        return "http_stream"
    return "unknown"


def validate_stream_url(url: str) -> ValidationResult:
    """Validate a direct stream URL without assuming HTML webpages are streams."""
    if not url or not url.strip():
        return ValidationResult(False, "Stream URL is empty.")
    cleaned = url.strip()
    parsed = urlparse(cleaned)
    scheme = parsed.scheme.lower()

    if scheme not in SUPPORTED_STREAM_SCHEMES:
        return ValidationResult(
            False,
            f"Unsupported URL scheme '{scheme}'. Expected one of: {', '.join(sorted(SUPPORTED_STREAM_SCHEMES))}.",
        )
    if not parsed.netloc:
        return ValidationResult(False, "Stream URL is missing a host/netloc.")

    protocol = classify_stream_protocol(cleaned)
    if protocol == "http_or_webpage":
        return ValidationResult(
            True,
            "URL uses HTTP/HTTPS without an explicit .m3u8/.mjpeg stream extension. "
            "If this is an HTML webpage rather than a direct video stream, OpenCV/FFmpeg may fail to open it.",
            detected_protocol=protocol,
        )
    return ValidationResult(True, f"Valid {protocol.upper()} stream URL.", detected_protocol=protocol)


def validate_thresholds(confidence: float, iou: float) -> Tuple[float, float]:
    """Clamp confidence and IoU thresholds to valid [0.01, 0.99] bounds."""
    conf = max(0.01, min(0.99, float(confidence)))
    iou_val = max(0.01, min(0.99, float(iou)))
    return conf, iou_val
