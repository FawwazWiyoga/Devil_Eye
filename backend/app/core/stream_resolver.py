"""Pluggable public CCTV portal stream resolver with rate-limiting and honest reporting."""

from __future__ import annotations

import asyncio
import json
import re
import time
from abc import ABC, abstractmethod
from datetime import datetime, timezone
from typing import Any, Dict, Optional
from urllib.parse import urljoin, urlparse

import httpx

from backend.app.models import ResolvedStreamResponse, StreamResolutionType
from backend.app.utils.logger import get_logger, sanitize_url
from backend.app.utils.validators import classify_stream_protocol

logger = get_logger("stream_resolver")

USER_AGENT = "CCTV-Vision-Research/2.0 (+https://github.com/research-atcs-indonesia)"

_DIRECT_HLS_RE = re.compile(
    r"""(https?://[^\s'"<>\\]+\.m3u8(?:\?[^\s'"<>\\]*)?)""",
    re.IGNORECASE,
)
_DIRECT_MJPEG_RE = re.compile(
    r"""(https?://[^\s'"<>\\]+\.(?:mjpg|mjpeg)(?:\?[^\s'"<>\\]*)?)""",
    re.IGNORECASE,
)
_DIRECT_RTSP_RE = re.compile(
    r"""(rtsp://[^\s'"<>\\]+)""",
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


def _now_utc_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class HostRateLimiter:
    """Simple per-host rate limiter so outbound portal checks are never aggressive."""

    def __init__(self, min_interval_sec: float = 1.0) -> None:
        self.min_interval_sec = min_interval_sec
        self._last_request: Dict[str, float] = {}

    async def wait_if_needed(self, url: str) -> None:
        host = urlparse(url).netloc.lower()
        if not host:
            return
        now = time.monotonic()
        prev = self._last_request.get(host)
        if prev is not None:
            delta = now - prev
            if delta < self.min_interval_sec:
                await asyncio.sleep(self.min_interval_sec - delta)
        self._last_request[host] = time.monotonic()


class BasePortalAdapter(ABC):
    """Base adapter for resolving a public CCTV portal URL into a playable stream."""

    name: str = "base"

    @abstractmethod
    async def resolve(
        self,
        portal_url: str,
        client: httpx.AsyncClient,
        extra_params: Optional[Dict[str, Any]] = None,
        source_id: Optional[str] = None,
    ) -> ResolvedStreamResponse:
        """Resolve portal_url into a ResolvedStreamResponse."""


class GenericPortalAdapter(BasePortalAdapter):
    """Lightweight HTML/JS inspection adapter for generic public CCTV portals."""

    name = "generic"

    async def resolve(
        self,
        portal_url: str,
        client: httpx.AsyncClient,
        extra_params: Optional[Dict[str, Any]] = None,
        source_id: Optional[str] = None,
    ) -> ResolvedStreamResponse:
        proto = classify_stream_protocol(portal_url)
        if proto == "hls":
            return ResolvedStreamResponse(
                source_id=source_id,
                portal_url=portal_url,
                resolution_type=StreamResolutionType.HLS,
                resolved_url=portal_url,
                adapter_used=self.name,
                reachable=True,
                message="Direct HLS (.m3u8) stream URL.",
                checked_at_utc=_now_utc_iso(),
            )
        if proto == "mjpeg":
            return ResolvedStreamResponse(
                source_id=source_id,
                portal_url=portal_url,
                resolution_type=StreamResolutionType.MJPEG,
                resolved_url=portal_url,
                adapter_used=self.name,
                reachable=True,
                message="Direct MJPEG stream URL.",
                checked_at_utc=_now_utc_iso(),
            )
        if proto == "rtsp":
            return ResolvedStreamResponse(
                source_id=source_id,
                portal_url=portal_url,
                resolution_type=StreamResolutionType.DIRECT,
                resolved_url=portal_url,
                adapter_used=self.name,
                reachable=True,
                message="Direct RTSP stream URL.",
                checked_at_utc=_now_utc_iso(),
            )

        try:
            resp = await client.get(portal_url, follow_redirects=True)
        except httpx.TimeoutException:
            return ResolvedStreamResponse(
                source_id=source_id,
                portal_url=portal_url,
                resolution_type=StreamResolutionType.UNRESOLVED,
                adapter_used=self.name,
                reachable=False,
                message="Portal timed out during inspection.",
                checked_at_utc=_now_utc_iso(),
            )
        except Exception as exc:
            return ResolvedStreamResponse(
                source_id=source_id,
                portal_url=portal_url,
                resolution_type=StreamResolutionType.UNRESOLVED,
                adapter_used=self.name,
                reachable=False,
                message=f"Portal unreachable: {exc}",
                checked_at_utc=_now_utc_iso(),
            )

        if resp.status_code >= 400:
            return ResolvedStreamResponse(
                source_id=source_id,
                portal_url=portal_url,
                resolution_type=StreamResolutionType.UNRESOLVED,
                adapter_used=self.name,
                http_status=resp.status_code,
                reachable=False,
                message=f"Portal returned HTTP {resp.status_code}.",
                checked_at_utc=_now_utc_iso(),
            )

        html = resp.text
        html_norm = html.replace("\\/", "/")
        lower_html = html_norm.lower()
        if any(marker in lower_html for marker in ("g-recaptcha", "cf-turnstile", "hcaptcha")):
            return ResolvedStreamResponse(
                source_id=source_id,
                portal_url=portal_url,
                resolution_type=StreamResolutionType.UNRESOLVED,
                adapter_used=self.name,
                http_status=resp.status_code,
                reachable=True,
                message="Portal is protected by anti-bot/CAPTCHA; out of scope per policy.",
                checked_at_utc=_now_utc_iso(),
            )

        for match in _DIRECT_HLS_RE.findall(html_norm):
            cand = match.strip()
            return ResolvedStreamResponse(
                source_id=source_id,
                portal_url=portal_url,
                resolution_type=StreamResolutionType.HLS,
                resolved_url=cand,
                adapter_used=self.name,
                http_status=resp.status_code,
                reachable=True,
                message="Extracted HLS (.m3u8) stream from portal HTML.",
                checked_at_utc=_now_utc_iso(),
            )

        for match in _DIRECT_MJPEG_RE.findall(html):
            cand = match.replace("\\/", "/").strip()
            return ResolvedStreamResponse(
                source_id=source_id,
                portal_url=portal_url,
                resolution_type=StreamResolutionType.MJPEG,
                resolved_url=cand,
                adapter_used=self.name,
                http_status=resp.status_code,
                reachable=True,
                message="Extracted MJPEG stream from portal HTML.",
                checked_at_utc=_now_utc_iso(),
            )

        for match in _DIRECT_RTSP_RE.findall(html):
            cand = match.replace("\\/", "/").strip()
            return ResolvedStreamResponse(
                source_id=source_id,
                portal_url=portal_url,
                resolution_type=StreamResolutionType.DIRECT,
                resolved_url=cand,
                adapter_used=self.name,
                http_status=resp.status_code,
                reachable=True,
                message="Extracted RTSP stream from portal HTML.",
                checked_at_utc=_now_utc_iso(),
            )

        for src in _VIDEO_SRC_RE.findall(html):
            cand = urljoin(str(resp.url), src.strip())
            if not cand.startswith("blob:"):
                rtype = (
                    StreamResolutionType.HLS
                    if ".m3u8" in cand.lower()
                    else StreamResolutionType.DIRECT
                )
                return ResolvedStreamResponse(
                    source_id=source_id,
                    portal_url=portal_url,
                    resolution_type=rtype,
                    resolved_url=cand,
                    adapter_used=self.name,
                    http_status=resp.status_code,
                    reachable=True,
                    message="Extracted <video>/<source> URL from portal HTML.",
                    checked_at_utc=_now_utc_iso(),
                )

        for iframe_src in _IFRAME_SRC_RE.findall(html):
            cand = urljoin(str(resp.url), iframe_src.strip())
            if cand.startswith(("http://", "https://")) and "recaptcha" not in cand.lower():
                return ResolvedStreamResponse(
                    source_id=source_id,
                    portal_url=portal_url,
                    resolution_type=StreamResolutionType.IFRAME_EMBED,
                    resolved_url=cand,
                    adapter_used=self.name,
                    http_status=resp.status_code,
                    reachable=True,
                    message="Extracted embeddable iframe player URL.",
                    checked_at_utc=_now_utc_iso(),
                )

        return ResolvedStreamResponse(
            source_id=source_id,
            portal_url=portal_url,
            resolution_type=StreamResolutionType.UNRESOLVED,
            adapter_used=self.name,
            http_status=resp.status_code,
            reachable=True,
            message=(
                "Portal reachable, but no static HLS/MJPEG/iframe stream found in HTML "
                "(likely loaded dynamically by client-side JS or requires interactive map selection)."
            ),
            checked_at_utc=_now_utc_iso(),
        )


class SolokPortalAdapter(BasePortalAdapter):
    """Adapter for Diskominfo Kota Solok (kominfo.solokkota.go.id/showcctv)."""

    name = "solok"

    async def resolve(
        self,
        portal_url: str,
        client: httpx.AsyncClient,
        extra_params: Optional[Dict[str, Any]] = None,
        source_id: Optional[str] = None,
    ) -> ResolvedStreamResponse:
        target_code = (extra_params or {}).get("kode_cctv", "SRY01")
        try:
            resp = await client.get(portal_url, follow_redirects=True)
        except Exception as exc:
            return ResolvedStreamResponse(
                source_id=source_id,
                portal_url=portal_url,
                resolution_type=StreamResolutionType.UNRESOLVED,
                adapter_used=self.name,
                reachable=False,
                message=f"Kota Solok portal unreachable: {exc}",
                checked_at_utc=_now_utc_iso(),
            )

        if resp.status_code >= 400:
            return ResolvedStreamResponse(
                source_id=source_id,
                portal_url=portal_url,
                resolution_type=StreamResolutionType.UNRESOLVED,
                adapter_used=self.name,
                http_status=resp.status_code,
                reachable=False,
                message=f"Kota Solok portal returned HTTP {resp.status_code}.",
                checked_at_utc=_now_utc_iso(),
            )

        m = re.search(r"const\s+rawData\s*=\s*(\[.*?\]);", resp.text, re.S)
        if m:
            try:
                items = json.loads(m.group(1))
                chosen = None
                for cam in items:
                    if cam.get("kode_cctv") == target_code and str(cam.get("url_cctv", "")).strip():
                        chosen = cam
                        break
                if chosen is None:
                    # Fallback to first active camera in the public directory if target_code is offline/removed
                    for cam in items:
                        if str(cam.get("url_cctv", "")).strip():
                            chosen = cam
                            break
                if chosen is not None:
                    stream_url = str(chosen.get("url_cctv", "")).strip()
                    return ResolvedStreamResponse(
                        source_id=source_id,
                        portal_url=portal_url,
                        resolution_type=StreamResolutionType.HLS,
                        resolved_url=stream_url,
                        adapter_used=self.name,
                        http_status=resp.status_code,
                        reachable=True,
                        message=(
                            f"Resolved {chosen.get('judul_cctv', target_code)} "
                            f"({chosen.get('kode_cctv', '')}) HLS stream."
                        ),
                        checked_at_utc=_now_utc_iso(),
                    )
            except Exception as exc:
                logger.warning("Failed parsing Solok rawData JSON: %s", exc)

        return await GenericPortalAdapter().resolve(
            portal_url, client, extra_params=extra_params, source_id=source_id
        )


class LewatmanaAdapter(BasePortalAdapter):
    """Adapter for Lewatmana.com public camera pages."""

    name = "lewatmana"

    async def resolve(
        self,
        portal_url: str,
        client: httpx.AsyncClient,
        extra_params: Optional[Dict[str, Any]] = None,
        source_id: Optional[str] = None,
    ) -> ResolvedStreamResponse:
        # Delegate to generic HTML/iframe/HLS inspection first; never bypass protections
        res = await GenericPortalAdapter().resolve(
            portal_url, client, extra_params=extra_params, source_id=source_id
        )
        res.adapter_used = self.name
        return res


class BPJTAdapter(BasePortalAdapter):
    """Adapter for BPJT / Bina Marga toll-road portals (supports optional id_ruas)."""

    name = "bpjt"

    async def resolve(
        self,
        portal_url: str,
        client: httpx.AsyncClient,
        extra_params: Optional[Dict[str, Any]] = None,
        source_id: Optional[str] = None,
    ) -> ResolvedStreamResponse:
        id_ruas = str((extra_params or {}).get("id_ruas", "")).strip()
        target_url = portal_url
        if id_ruas and "id_ruas=" not in target_url:
            sep = "&" if "?" in target_url else "?"
            target_url = f"{target_url}{sep}id_ruas={id_ruas}"

        res = await GenericPortalAdapter().resolve(
            target_url, client, extra_params=extra_params, source_id=source_id
        )
        res.adapter_used = self.name
        if res.resolution_type == StreamResolutionType.UNRESOLVED and not id_ruas:
            res.message = (
                "Toll portal reachable, but individual camera stream requires selecting a "
                "toll segment (id_ruas) or interactive map camera on the official portal."
            )
        return res


class StreamResolver:
    """Coordinates pluggable portal adapters with per-host rate limiting."""

    def __init__(
        self, timeout_sec: float = 8.0, min_interval_sec: float = 1.0
    ) -> None:
        self.timeout_sec = timeout_sec
        self.rate_limiter = HostRateLimiter(min_interval_sec=min_interval_sec)
        self.adapters: Dict[str, BasePortalAdapter] = {
            "generic": GenericPortalAdapter(),
            "solok": SolokPortalAdapter(),
            "lewatmana": LewatmanaAdapter(),
            "bpjt": BPJTAdapter(),
        }

    async def resolve(
        self,
        portal_url: str,
        adapter_name: str = "generic",
        extra_params: Optional[Dict[str, Any]] = None,
        source_id: Optional[str] = None,
    ) -> ResolvedStreamResponse:
        cleaned = portal_url.strip()
        adapter = self.adapters.get(adapter_name.lower(), self.adapters["generic"])
        await self.rate_limiter.wait_if_needed(cleaned)

        logger.info(
            "Resolving portal (%s adapter): %s",
            adapter.name,
            sanitize_url(cleaned),
        )
        async with httpx.AsyncClient(
            timeout=self.timeout_sec,
            headers={"User-Agent": USER_AGENT},
            verify=True,
        ) as client:
            result = await adapter.resolve(
                cleaned, client, extra_params=extra_params, source_id=source_id
            )

        logger.info(
            "Resolve result [%s]: type=%s reachable=%s msg=%s",
            source_id or sanitize_url(cleaned),
            result.resolution_type.value,
            result.reachable,
            result.message,
        )
        return result
