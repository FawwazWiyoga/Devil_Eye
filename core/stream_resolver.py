"""Experimental public webpage stream resolver (for public ATCS/CCTV trial pages).

Attempts to extract a direct media stream URL (HLS .m3u8, MJPEG, RTSP, MP4)
from a public HTML webpage without bypassing authentication, CAPTCHAs, or
anti-bot protections.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Optional
from urllib.parse import urljoin

import requests

from utils.logger import get_logger, sanitize_url
from utils.validators import classify_stream_protocol

logger = get_logger("stream_resolver")

_DIRECT_STREAM_RE = re.compile(
    r"""(https?://[^\s'"<>\\]+\.(?:m3u8|mjpg|mjpeg|mp4)(?:\?[^\s'"<>\\]*)?|rtsp://[^\s'"<>\\]+)""",
    re.IGNORECASE,
)
_VIDEO_SRC_RE = re.compile(
    r"""<(?:video|source)\b[^>]*\bsrc=['"]([^'"]+)['"]""",
    re.IGNORECASE,
)
_IFRAME_SRC_RE = re.compile(
    r"""<iframe\b[^>]*\bsrc=['"]([^'"]+)['"]""",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class StreamResolutionResult:
    """Result of attempting to resolve a URL into a direct OpenCV-readable stream."""

    resolved_url: Optional[str]
    was_webpage: bool
    message: str


def resolve_public_stream_url(
    url: str, timeout_sec: float = 10.0, _depth: int = 0
) -> StreamResolutionResult:
    """Return a direct stream URL if already direct, or extract one from a public HTML page."""
    cleaned = url.strip()
    protocol = classify_stream_protocol(cleaned)
    if protocol != "http_or_webpage":
        return StreamResolutionResult(
            resolved_url=cleaned,
            was_webpage=False,
            message=f"Direct {protocol.upper()} stream URL.",
        )

    if _depth > 1:
        return StreamResolutionResult(
            resolved_url=None,
            was_webpage=True,
            message="Reached maximum iframe/page resolution depth without finding a direct stream.",
        )

    logger.info("Inspecting public webpage for embedded stream URL: %s", sanitize_url(cleaned))
    try:
        resp = requests.get(
            cleaned,
            timeout=timeout_sec,
            headers={"User-Agent": "CCTV-Vision-Research/1.0"},
        )
        resp.raise_for_status()
    except Exception as exc:
        return StreamResolutionResult(
            resolved_url=None,
            was_webpage=True,
            message=f"Failed to fetch public webpage: {exc}",
        )

    html = resp.text

    # 1. Look for explicit .m3u8 / .mjpg / rtsp:// / .mp4 URLs in HTML/JSON
    for match in _DIRECT_STREAM_RE.findall(html):
        candidate = match.strip()
        logger.info("Resolved direct stream candidate: %s", sanitize_url(candidate))
        return StreamResolutionResult(
            resolved_url=candidate,
            was_webpage=True,
            message="Extracted direct stream URL from public webpage.",
        )

    # 2. Look for <video src="..."> or <source src="...">
    for src in _VIDEO_SRC_RE.findall(html):
        candidate = urljoin(cleaned, src.strip())
        if not candidate.startswith("blob:"):
            logger.info("Resolved <video>/<source> URL: %s", sanitize_url(candidate))
            return StreamResolutionResult(
                resolved_url=candidate,
                was_webpage=True,
                message="Extracted <video>/<source> URL from public webpage.",
            )

    # 3. Check one level of <iframe> if present
    for iframe_src in _IFRAME_SRC_RE.findall(html):
        iframe_url = urljoin(cleaned, iframe_src.strip())
        if iframe_url.startswith(("http://", "https://")) and iframe_url != cleaned:
            sub = resolve_public_stream_url(iframe_url, timeout_sec=timeout_sec, _depth=_depth + 1)
            if sub.resolved_url:
                return sub

    return StreamResolutionResult(
        resolved_url=None,
        was_webpage=True,
        message=(
            "Public webpage loaded, but no static .m3u8 / RTSP / MJPEG stream URL was found in HTML "
            "(the player likely loads its stream dynamically via client-side JavaScript)."
        ),
    )
