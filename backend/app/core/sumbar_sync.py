"""Live discovery & registry sync for official public Sumatera Barat CCTV portals.

Only integrates open, unauthenticated public government portals:
- Diskominfo Kota Padang (streamcctv.padang.go.id)
- Diskominfo Kota Bukittinggi (hls.bukittinggikota.go.id/api/get-list-camera)
- Diskominfo Kota Solok (kominfo.solokkota.go.id/showcctv)
- CCTV Command Center Kab. Pesisir Selatan (cctv.pesisirselatankab.go.id/api.php)
"""

from __future__ import annotations

import asyncio
import json
import re
from datetime import datetime, timezone
from typing import Any, Dict, List, Tuple

import httpx

from backend.app.core.source_registry import SourceRegistry, _slugify
from backend.app.core.stream_resolver import USER_AGENT, _PADANG_CAM_RE
from backend.app.models import (
    CCTVSource,
    CCTVSourceCreate,
    SourceCategory,
    SourceStatusEnum,
    StreamResolutionType,
)
from backend.app.utils.logger import get_logger

logger = get_logger("sumbar_sync")

PADANG_PORTAL = "https://streamcctv.padang.go.id"
BUKITTINGGI_PORTAL = "https://cctv.bukittinggikota.go.id"
BUKITTINGGI_API = "https://hls.bukittinggikota.go.id/api/get-list-camera"
SOLOK_PORTAL = "https://kominfo.solokkota.go.id/showcctv"
PESSEL_PORTAL = "https://cctv.pesisirselatankab.go.id"
PESSEL_API = "https://cctv.pesisirselatankab.go.id/api.php?action=get_cameras"

# Approximate real coordinates for Padang public facility clusters
_PADANG_COORDS: Dict[str, Tuple[float, float]] = {
    "pasar alai": (-0.9163, 100.3712),
    "puskesmas pemancungan": (-0.9612, 100.3658),
    "pasar nanggalo": (-0.9012, 100.3663),
    "mpp plaza andalas": (-0.9478, 100.3547),
    "pasar belimbing": (-0.9056, 100.4092),
    "pasar bandar buat": (-0.9502, 100.4275),
    "puskesmas ulak karang": (-0.9136, 100.3514),
    "balaikota": (-0.8768, 100.3881),
    "bapenda": (-0.9412, 100.3635),
}

# Approximate real coordinates for Kota Solok intersections (fallback grid when portal lacks lat/lng)
_SOLOK_CENTER = (-0.7978, 100.6562)


def _now_utc() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _padang_coords_for(name: str, idx: int) -> Tuple[float, float]:
    lower = name.lower()
    for key, (lat, lng) in _PADANG_COORDS.items():
        if key in lower:
            # Tiny deterministic offset so multiple cameras at the same site don't overlap identically
            offset = (idx % 6) * 0.00035
            return round(lat + offset * 0.5, 6), round(lng + offset, 6)
    return round(-0.9271 + (idx % 5) * 0.002, 6), round(100.3872 + (idx // 5) * 0.002, 6)


def _solok_coords_for(idx: int) -> Tuple[float, float]:
    row, col = divmod(idx, 5)
    return round(_SOLOK_CENTER[0] + (row - 1.5) * 0.0025, 6), round(
        _SOLOK_CENTER[1] + (col - 2.0) * 0.0025, 6
    )


async def _fetch_padang(client: httpx.AsyncClient) -> Tuple[List[Dict[str, Any]], str]:
    try:
        r = await client.get(PADANG_PORTAL, follow_redirects=True)
        r.raise_for_status()
        matches = _PADANG_CAM_RE.findall(r.text)
        seen_names: Dict[str, int] = {}
        cams: List[Dict[str, Any]] = []
        for idx, (url, raw_name) in enumerate(matches):
            base = raw_name.strip()
            count = seen_names.get(base, 0) + 1
            seen_names[base] = count
            display_name = f"{base} ({count})" if count > 1 else base
            lat, lng = _padang_coords_for(base, idx)
            # Store short stream key segment for reliable runtime matching
            parts = [p for p in url.split("/") if p]
            stream_key = parts[parts.index("stream") + 1] if "stream" in parts else ""
            cams.append(
                {
                    "id": f"padang-{_slugify(display_name)}",
                    "name": display_name,
                    "city": "Kota Padang",
                    "province": "Sumatera Barat",
                    "category": SourceCategory.ATCS_CITY,
                    "portal_url": PADANG_PORTAL,
                    "latitude": lat,
                    "longitude": lng,
                    "adapter": "padang",
                    "notes": "Official Diskominfo Kota Padang public CCTV (HLS-LL)",
                    "extra_params": {
                        "camera_index": idx,
                        "camera_name": base,
                        "stream_key": stream_key,
                    },
                    "resolved_url": url,
                }
            )
        return cams, f"ok ({len(cams)} cameras)"
    except Exception as exc:
        logger.warning("Padang sync failed: %s", exc)
        return [], f"error: {exc}"


async def _fetch_bukittinggi(client: httpx.AsyncClient) -> Tuple[List[Dict[str, Any]], str]:
    try:
        r = await client.get(BUKITTINGGI_API, follow_redirects=True)
        r.raise_for_status()
        locations = r.json()
        cams: List[Dict[str, Any]] = []
        if isinstance(locations, list):
            for loc in locations:
                loc_id = str(loc.get("id", "")).strip()
                loc_name = str(loc.get("nama_lokasi", "")).strip()
                try:
                    lat = float(loc.get("latitude", -0.3055))
                    lng = float(loc.get("longitude", 100.3692))
                except (TypeError, ValueError):
                    lat, lng = -0.3055, 100.3692
                list_cam = loc.get("listCamera") or []
                for c_idx, cam in enumerate(list_cam):
                    s_url = str(cam.get("stream_url", "")).strip()
                    if not s_url:
                        continue
                    cam_tag = str(cam.get("nama_kamera", "")).strip()
                    name = f"{loc_name} {cam_tag}".strip()
                    offset = c_idx * 0.00018
                    cams.append(
                        {
                            "id": f"bkt-{loc_id}-{_slugify(cam_tag or str(c_idx))}",
                            "name": name,
                            "city": "Kota Bukittinggi",
                            "province": "Sumatera Barat",
                            "category": SourceCategory.ATCS_CITY,
                            "portal_url": BUKITTINGGI_PORTAL,
                            "latitude": round(lat + offset, 6),
                            "longitude": round(lng + offset, 6),
                            "adapter": "bukittinggi",
                            "notes": "Official Diskominfo Kota Bukittinggi public CCTV (HLS)",
                            "extra_params": {
                                "location_id": loc_id,
                                "camera_name": cam_tag,
                                "api_url": BUKITTINGGI_API,
                            },
                            "resolved_url": s_url,
                        }
                    )
        return cams, f"ok ({len(cams)} cameras)"
    except Exception as exc:
        logger.warning("Bukittinggi sync failed: %s", exc)
        return [], f"error: {exc}"


async def _fetch_solok(client: httpx.AsyncClient) -> Tuple[List[Dict[str, Any]], str]:
    try:
        r = await client.get(SOLOK_PORTAL, follow_redirects=True)
        r.raise_for_status()
        m = re.search(r"const\s+rawData\s*=\s*(\[.*?\]);", r.text, re.S)
        items = json.loads(m.group(1)) if m else []
        cams: List[Dict[str, Any]] = []
        for idx, it in enumerate(items):
            url = str(it.get("url_sub_cctv") or it.get("url_cctv") or "").strip()
            if not url:
                continue
            id_sub = str(it.get("id_sub", idx))
            name = str(it.get("nama_sub_cctv") or it.get("judul_cctv") or f"Solok Cam {idx}").strip()
            lat, lng = _solok_coords_for(idx)
            # Keep existing primary thesis ID for Simpang Surya 1
            src_id = (
                "diskominfo-solok-sry01"
                if "simpang surya 1" in name.lower()
                else f"solok-{id_sub}-{_slugify(name)}"
            )
            cams.append(
                {
                    "id": src_id,
                    "name": name,
                    "city": "Kota Solok",
                    "province": "Sumatera Barat",
                    "category": SourceCategory.ATCS_CITY,
                    "portal_url": SOLOK_PORTAL,
                    "latitude": lat,
                    "longitude": lng,
                    "adapter": "solok",
                    "notes": "Official Diskominfo Kota Solok public CCTV (HLS)",
                    "extra_params": {
                        "id_sub": id_sub,
                        "nama_sub_cctv": name,
                    },
                    "resolved_url": url,
                }
            )
        return cams, f"ok ({len(cams)} cameras)"
    except Exception as exc:
        logger.warning("Solok sync failed: %s", exc)
        return [], f"error: {exc}"


async def _fetch_pessel(client: httpx.AsyncClient) -> Tuple[List[Dict[str, Any]], str]:
    try:
        r = await client.get(PESSEL_API, follow_redirects=True)
        r.raise_for_status()
        data = r.json()
        cameras = data.get("cameras", []) if isinstance(data, dict) else []
        cams: List[Dict[str, Any]] = []
        for cam in cameras:
            url = str(cam.get("streamUrl", "")).strip()
            if not url:
                continue
            if url.startswith("http://"):
                url = "https://" + url[7:]
            cid = str(cam.get("id", "")).strip()
            name = str(cam.get("name") or f"Pessel Cam {cid}").strip()
            loc = str(cam.get("location") or "").strip()
            try:
                lat = float(cam.get("lat", -1.3517))
                lng = float(cam.get("lng", 100.5668))
            except (TypeError, ValueError):
                lat, lng = -1.3517, 100.5668
            cams.append(
                {
                    "id": f"pessel-{cid}-{_slugify(name)}",
                    "name": f"{name}" + (f" — {loc}" if loc and loc.lower() not in name.lower() else ""),
                    "city": "Kab. Pesisir Selatan",
                    "province": "Sumatera Barat",
                    "category": SourceCategory.ATCS_CITY,
                    "portal_url": PESSEL_PORTAL,
                    "latitude": round(lat, 6),
                    "longitude": round(lng, 6),
                    "adapter": "pesisir_selatan",
                    "notes": "Official CCTV Command Center Kab. Pesisir Selatan (HLS)",
                    "extra_params": {
                        "camera_id": cid,
                        "api_url": PESSEL_API,
                    },
                    "resolved_url": url,
                }
            )
        return cams, f"ok ({len(cams)} cameras)"
    except Exception as exc:
        logger.warning("Pesisir Selatan sync failed: %s", exc)
        return [], f"error: {exc}"


async def sync_sumbar_sources(
    registry: SourceRegistry, timeout_sec: float = 12.0, persist: bool = False
) -> Dict[str, Any]:
    """Fetch all official open Sumatera Barat portals concurrently and update registry.

    Runtime-resolved HLS URLs are kept in memory (never written raw to sources.json)
    so the dashboard stays honest and never relies on stale hardcoded URLs.
    """
    async with httpx.AsyncClient(
        timeout=timeout_sec,
        headers={"User-Agent": USER_AGENT},
        verify=True,
    ) as client:
        (padang, p_msg), (bkt, b_msg), (solok, s_msg), (pessel, ps_msg) = (
            await asyncio.gather(
                _fetch_padang(client),
                _fetch_bukittinggi(client),
                _fetch_solok(client),
                _fetch_pessel(client),
            )
        )

    now = _now_utc()
    all_items = padang + bkt + solok + pessel
    added = 0
    updated = 0

    for item in all_items:
        src_id = item["id"]
        resolved_url = item.pop("resolved_url")
        existing = registry.get(src_id)
        if existing is None:
            payload = CCTVSourceCreate(**item)
            registry.add_source(payload, persist=False)
            added += 1
        else:
            existing.name = item["name"]
            existing.latitude = item["latitude"]
            existing.longitude = item["longitude"]
            existing.extra_params = item["extra_params"]
            existing.adapter = item["adapter"]
            existing.portal_url = item["portal_url"]
            updated += 1

        registry.update_runtime_status(
            source_id=src_id,
            status=SourceStatusEnum.CONNECTED,
            resolution_type=StreamResolutionType.HLS,
            resolved_stream_url=resolved_url,
            last_checked_utc=now,
            last_error="",
        )

    if persist and all_items:
        registry.save()

    return {
        "synced_at_utc": now,
        "total_discovered": len(all_items),
        "added": added,
        "updated": updated,
        "portals": {
            "Kota Padang": p_msg,
            "Kota Bukittinggi": b_msg,
            "Kota Solok": s_msg,
            "Kab. Pesisir Selatan": ps_msg,
        },
        "summary": registry.summary(),
    }
