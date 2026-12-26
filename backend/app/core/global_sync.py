"""Live discovery & registry sync for open, unauthenticated global public CCTV APIs.

Every source here is an official government open-data endpoint requiring NO API key,
NO login, and NO anti-bot bypass:
- Singapore (LTA Data.gov.sg) — live JPEG traffic snapshots
- London, United Kingdom (TfL JamCams) — live MP4 clips & JPEG snapshots
- Finland (Fintraffic Digitraffic) — weather/traffic road camera snapshots (CC BY 4.0)
- Austin, Texas, USA (City of Austin Open Data) — roadway traffic snapshots
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from typing import Any, Dict, List, Tuple

import httpx

from backend.app.core.source_registry import SourceRegistry, _slugify
from backend.app.core.stream_resolver import USER_AGENT
from backend.app.models import (
    CCTVSourceCreate,
    SourceCategory,
    SourceStatusEnum,
    StreamResolutionType,
)
from backend.app.utils.logger import get_logger

logger = get_logger("global_sync")

SG_API = "https://api.data.gov.sg/v1/transport/traffic-images"
TFL_API = "https://api.tfl.gov.uk/Place/Type/JamCam"
FINLAND_API = "https://tie.digitraffic.fi/api/weathercam/v1/stations"
AUSTIN_API = "https://data.austintexas.gov/resource/b4k4-adkb.json"
CALGARY_API = "https://data.calgary.ca/resource/k7p9-kppz.json"


def _now_utc() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


async def _fetch_singapore(client: httpx.AsyncClient) -> Tuple[List[Dict[str, Any]], str]:
    try:
        r = await client.get(SG_API, follow_redirects=True)
        r.raise_for_status()
        cams_raw = (r.json().get("items") or [{}])[0].get("cameras") or []
        out: List[Dict[str, Any]] = []
        for cam in cams_raw:
            img_url = str(cam.get("image") or "").strip()
            loc = cam.get("location") or {}
            if not img_url or "latitude" not in loc or "longitude" not in loc:
                continue
            cid = str(cam.get("camera_id") or "")
            out.append(
                {
                    "id": f"sg-{_slugify(cid)}",
                    "name": f"Singapore Traffic Cam #{cid}",
                    "city": "Singapore",
                    "province": "Singapore",
                    "country": "Singapore",
                    "category": SourceCategory.ATCS_CITY,
                    "portal_url": "https://onemotoring.lta.gov.sg",
                    "latitude": round(float(loc["latitude"]), 6),
                    "longitude": round(float(loc["longitude"]), 6),
                    "adapter": "global_snapshot",
                    "notes": "Official LTA Singapore Open Data traffic snapshot (data.gov.sg)",
                    "resolved_url": img_url,
                    "res_type": StreamResolutionType.SNAPSHOT,
                }
            )
        return out, f"ok ({len(out)} cameras)"
    except Exception as exc:
        logger.warning("Singapore sync failed: %s", exc)
        return [], f"error: {exc}"


async def _fetch_london(client: httpx.AsyncClient, limit: int = 80) -> Tuple[List[Dict[str, Any]], str]:
    try:
        r = await client.get(TFL_API, follow_redirects=True)
        r.raise_for_status()
        places = r.json() if isinstance(r.json(), list) else []
        out: List[Dict[str, Any]] = []
        for p in places:
            if len(out) >= limit:
                break
            props = {str(item.get("key")): str(item.get("value")) for item in (p.get("additionalProperties") or [])}
            if props.get("available", "").lower() != "true":
                continue
            video_url = props.get("videoUrl", "").strip()
            image_url = props.get("imageUrl", "").strip()
            lat, lon = p.get("lat"), p.get("lon")
            if lat is None or lon is None or not (video_url or image_url):
                continue
            name = str(p.get("commonName") or "London JamCam").strip()
            pid = str(p.get("id") or _slugify(name))
            out.append(
                {
                    "id": f"uk-{_slugify(pid)}",
                    "name": f"{name}",
                    "city": "London",
                    "province": "Greater London",
                    "country": "United Kingdom",
                    "category": SourceCategory.ATCS_CITY,
                    "portal_url": "https://tfl.gov.uk/traffic/status/",
                    "latitude": round(float(lat), 6),
                    "longitude": round(float(lon), 6),
                    "adapter": "global_mp4" if video_url else "global_snapshot",
                    "notes": "Official Transport for London (TfL) JamCam open feed",
                    "extra_params": {"image_url": image_url} if image_url else {},
                    "resolved_url": video_url or image_url,
                    "res_type": StreamResolutionType.MP4 if video_url else StreamResolutionType.SNAPSHOT,
                }
            )
        return out, f"ok ({len(out)} sampled)"
    except Exception as exc:
        logger.warning("London TfL sync failed: %s", exc)
        return [], f"error: {exc}"


async def _fetch_finland(client: httpx.AsyncClient, limit: int = 80) -> Tuple[List[Dict[str, Any]], str]:
    try:
        r = await client.get(
            FINLAND_API,
            headers={"Digitraffic-User": USER_AGENT, "User-Agent": USER_AGENT},
            follow_redirects=True,
        )
        r.raise_for_status()
        features = r.json().get("features") or []
        out: List[Dict[str, Any]] = []
        # Evenly sample across the country so the map shows broad coverage cleanly
        step = max(1, len(features) // limit)
        for feat in features[::step]:
            if len(out) >= limit:
                break
            coords = (feat.get("geometry") or {}).get("coordinates") or []
            props = feat.get("properties") or {}
            presets = [pr for pr in (props.get("presets") or []) if pr.get("inCollection")]
            if len(coords) < 2 or not presets:
                continue
            preset_id = str(presets[0].get("id") or "")
            if not preset_id:
                continue
            lon, lat = float(coords[0]), float(coords[1])
            st_name = str(props.get("name") or feat.get("id") or "Finland Road Cam").replace("_", " ")
            out.append(
                {
                    "id": f"fi-{_slugify(preset_id)}",
                    "name": st_name,
                    "city": "Finland Roads",
                    "province": "Finland",
                    "country": "Finland",
                    "category": SourceCategory.TOLL_ROAD,
                    "portal_url": "https://liikennetilanne.fintraffic.fi/",
                    "latitude": round(lat, 6),
                    "longitude": round(lon, 6),
                    "adapter": "global_snapshot",
                    "notes": "Official Fintraffic Digitraffic weather/road camera (CC BY 4.0)",
                    "resolved_url": f"https://weathercam.digitraffic.fi/{preset_id}.jpg",
                    "res_type": StreamResolutionType.SNAPSHOT,
                }
            )
        return out, f"ok ({len(out)} sampled)"
    except Exception as exc:
        logger.warning("Finland sync failed: %s", exc)
        return [], f"error: {exc}"


async def _fetch_austin(client: httpx.AsyncClient, limit: int = 80) -> Tuple[List[Dict[str, Any]], str]:
    try:
        r = await client.get(AUSTIN_API, follow_redirects=True)
        r.raise_for_status()
        rows = r.json() if isinstance(r.json(), list) else []
        out: List[Dict[str, Any]] = []
        for row in rows:
            if len(out) >= limit:
                break
            if str(row.get("camera_status", "")).upper() != "TURNED_ON":
                continue
            img_url = str(row.get("screenshot_address") or "").strip()
            coords = (row.get("location") or {}).get("coordinates") or []
            if not img_url or len(coords) < 2:
                continue
            lon, lat = float(coords[0]), float(coords[1])
            name = str(row.get("location_name") or f"Austin Cam {row.get('camera_id')}").strip().title()
            cid = str(row.get("camera_id") or _slugify(name))
            out.append(
                {
                    "id": f"us-atx-{_slugify(cid)}",
                    "name": name,
                    "city": "Austin",
                    "province": "Texas",
                    "country": "United States",
                    "category": SourceCategory.ATCS_CITY,
                    "portal_url": "https://www.austintexas.gov/department/traffic-cameras",
                    "latitude": round(lat, 6),
                    "longitude": round(lon, 6),
                    "adapter": "global_snapshot",
                    "notes": "Official City of Austin Open Data traffic camera snapshot",
                    "resolved_url": img_url,
                    "res_type": StreamResolutionType.SNAPSHOT,
                }
            )
        return out, f"ok ({len(out)} sampled)"
    except Exception as exc:
        logger.warning("Austin sync failed: %s", exc)
        return [], f"error: {exc}"


async def _fetch_calgary(client: httpx.AsyncClient, limit: int = 80) -> Tuple[List[Dict[str, Any]], str]:
    try:
        r = await client.get(CALGARY_API, follow_redirects=True)
        r.raise_for_status()
        rows = r.json() if isinstance(r.json(), list) else []
        out: List[Dict[str, Any]] = []
        step = max(1, len(rows) // limit)
        for row in rows[::step]:
            if len(out) >= limit:
                break
            cam_url_obj = row.get("camera_url") or {}
            img_url = str(cam_url_obj.get("url") or "").strip() if isinstance(cam_url_obj, dict) else ""
            coords = (row.get("point") or {}).get("coordinates") or []
            if not img_url or len(coords) < 2:
                continue
            lon, lat = float(coords[0]), float(coords[1])
            loc_name = str(row.get("camera_location") or "Calgary Traffic Cam").strip()
            quad = str(row.get("quadrant") or "").strip()
            display = f"{loc_name} ({quad})" if quad else loc_name
            out.append(
                {
                    "id": f"ca-yyc-{_slugify(loc_name)}",
                    "name": display,
                    "city": "Calgary",
                    "province": "Alberta",
                    "country": "Canada",
                    "category": SourceCategory.ATCS_CITY,
                    "portal_url": "https://trafficcam.calgary.ca/",
                    "latitude": round(lat, 6),
                    "longitude": round(lon, 6),
                    "adapter": "global_snapshot",
                    "notes": "Official City of Calgary Open Data traffic camera snapshot",
                    "resolved_url": img_url,
                    "res_type": StreamResolutionType.SNAPSHOT,
                }
            )
        return out, f"ok ({len(out)} sampled)"
    except Exception as exc:
        logger.warning("Calgary sync failed: %s", exc)
        return [], f"error: {exc}"


async def sync_global_sources(
    registry: SourceRegistry, timeout_sec: float = 12.0
) -> Dict[str, Any]:
    """Fetch open public government CCTV feeds across multiple continents concurrently."""
    async with httpx.AsyncClient(
        timeout=timeout_sec,
        headers={"User-Agent": USER_AGENT},
        verify=True,
    ) as client:
        (sg, sg_msg), (uk, uk_msg), (fi, fi_msg), (us, us_msg), (ca, ca_msg) = await asyncio.gather(
            _fetch_singapore(client),
            _fetch_london(client),
            _fetch_finland(client),
            _fetch_austin(client),
            _fetch_calgary(client),
        )

    now = _now_utc()
    all_items = sg + uk + fi + us + ca
    added = 0
    updated = 0

    for item in all_items:
        src_id = item["id"]
        resolved_url = item.pop("resolved_url")
        res_type = item.pop("res_type")
        existing = registry.get(src_id)
        if existing is None:
            registry.add_source(CCTVSourceCreate(**item), persist=False)
            added += 1
        else:
            existing.name = item["name"]
            existing.country = item["country"]
            existing.latitude = item["latitude"]
            existing.longitude = item["longitude"]
            updated += 1

        registry.update_runtime_status(
            source_id=src_id,
            status=SourceStatusEnum.CONNECTED,
            resolution_type=res_type,
            resolved_stream_url=resolved_url,
            last_checked_utc=now,
            last_error="",
        )

    return {
        "synced_at_utc": now,
        "total_discovered": len(all_items),
        "added": added,
        "updated": updated,
        "regions": {
            "Singapore (LTA)": sg_msg,
            "London, UK (TfL)": uk_msg,
            "Finland (Digitraffic)": fi_msg,
            "Austin, USA (Open Data)": us_msg,
            "Calgary, Canada (Open Data)": ca_msg,
        },
        "summary": registry.summary(),
    }
