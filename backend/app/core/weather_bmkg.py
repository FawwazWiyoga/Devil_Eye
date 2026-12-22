"""BMKG public weather forecast client for Sumatera Barat locations.

Uses the official open BMKG endpoint:
https://api.bmkg.go.id/publik/prakiraan-cuaca?adm4=<code>
Caches responses in memory (TTL 5 minutes) to keep requests polite and fast.
"""

from __future__ import annotations

import time
from typing import Any, Dict, List, Optional

import httpx

from backend.app.utils.logger import get_logger

logger = get_logger("weather_bmkg")

BMKG_API_URL = "https://api.bmkg.go.id/publik/prakiraan-cuaca"

# Verified ADM4 codes for supported Sumatera Barat regions
SUMBAR_ADM4: Dict[str, str] = {
    "Kota Padang": "13.71.01.1001",
    "Kota Bukittinggi": "13.75.01.1001",
    "Kota Solok": "13.72.01.1001",
    "Kab. Pesisir Selatan": "13.01.02.2001",
}

_CITY_ALIASES: Dict[str, str] = {
    "padang": "Kota Padang",
    "kota padang": "Kota Padang",
    "bukittinggi": "Kota Bukittinggi",
    "bkt": "Kota Bukittinggi",
    "kota bukittinggi": "Kota Bukittinggi",
    "solok": "Kota Solok",
    "kota solok": "Kota Solok",
    "pessel": "Kab. Pesisir Selatan",
    "painan": "Kab. Pesisir Selatan",
    "pesisir selatan": "Kab. Pesisir Selatan",
    "kab. pesisir selatan": "Kab. Pesisir Selatan",
}

_CACHE: Dict[str, Dict[str, Any]] = {}
_CACHE_TTL_SEC = 300.0


def normalize_city(name: Optional[str]) -> Optional[str]:
    if not name:
        return None
    key = name.strip().lower()
    if key in _CITY_ALIASES:
        return _CITY_ALIASES[key]
    for alias, canonical in _CITY_ALIASES.items():
        if alias in key:
            return canonical
    return None


def _weather_traffic_impact(weather_desc: str) -> Dict[str, Any]:
    """Translate BMKG weather condition into explainable traffic risk impact."""
    desc = (weather_desc or "").lower()
    if any(k in desc for k in ("petir", "lebat", "badai")):
        return {
            "level": "Tinggi",
            "factor_note": (
                "Hujan lebat/petir menurunkan jarak pandang dan kecepatan kendaraan, "
                "berpotensi meningkatkan risiko kemacetan serta genangan."
            ),
            "score_modifier": 0.6,
        }
    if "hujan" in desc:
        return {
            "level": "Sedang",
            "factor_note": (
                "Kondisi hujan membuat permukaan jalan licin dan pengendara cenderung "
                "melambat sehingga kepadatan lebih cepat terbentuk."
            ),
            "score_modifier": 0.3,
        }
    if any(k in desc for k in ("kabut", "asap", "udara kabur")):
        return {
            "level": "Sedang",
            "factor_note": (
                "Jarak pandang berkurang karena kabut/asap; pengendara diimbau menjaga jarak aman."
            ),
            "score_modifier": 0.25,
        }
    return {
        "level": "Rendah",
        "factor_note": "Cuaca relatif kondusif untuk arus lalu lintas normal.",
        "score_modifier": 0.0,
    }


def _parse_bmkg_payload(city: str, adm4: str, data: Dict[str, Any]) -> Dict[str, Any]:
    lokasi = data.get("lokasi") or {}
    groups = data.get("data") or []
    flat_slots: List[Dict[str, Any]] = []
    if groups and isinstance(groups[0], dict):
        cuaca_days = groups[0].get("cuaca") or []
        for day in cuaca_days:
            if isinstance(day, list):
                flat_slots.extend(day)

    current = flat_slots[0] if flat_slots else {}
    weather_desc = str(current.get("weather_desc") or "Tidak diketahui")
    impact = _weather_traffic_impact(weather_desc)

    forecast: List[Dict[str, Any]] = []
    for slot in flat_slots[:4]:
        forecast.append(
            {
                "local_datetime": slot.get("local_datetime"),
                "weather_desc": slot.get("weather_desc"),
                "temp_c": slot.get("t"),
                "humidity_pct": slot.get("hu"),
                "wind_kmh": slot.get("ws"),
                "wind_dir": slot.get("wd"),
            }
        )

    return {
        "available": True,
        "source": "BMKG Open Data (api.bmkg.go.id)",
        "city": city,
        "adm4": adm4,
        "area_label": f"{lokasi.get('desa', '')}, {lokasi.get('kecamatan', '')}".strip(", "),
        "weather_desc": weather_desc,
        "temp_c": current.get("t"),
        "humidity_pct": current.get("hu"),
        "wind_kmh": current.get("ws"),
        "wind_dir": current.get("wd"),
        "local_datetime": current.get("local_datetime"),
        "image_url": current.get("image"),
        "traffic_impact": impact,
        "forecast": forecast,
    }


async def fetch_bmkg_weather(
    city: str, client: Optional[httpx.AsyncClient] = None
) -> Dict[str, Any]:
    """Fetch BMKG weather for a supported Sumbar city with 5-minute caching."""
    canonical = normalize_city(city) or "Kota Padang"
    adm4 = SUMBAR_ADM4.get(canonical, SUMBAR_ADM4["Kota Padang"])

    now = time.monotonic()
    cached = _CACHE.get(canonical)
    if cached and (now - cached["_ts"] < _CACHE_TTL_SEC):
        return {k: v for k, v in cached.items() if k != "_ts"}

    async def _do_get(c: httpx.AsyncClient) -> Dict[str, Any]:
        resp = await c.get(BMKG_API_URL, params={"adm4": adm4}, follow_redirects=True)
        resp.raise_for_status()
        parsed = _parse_bmkg_payload(canonical, adm4, resp.json())
        _CACHE[canonical] = {**parsed, "_ts": time.monotonic()}
        return parsed

    try:
        if client is not None:
            return await _do_get(client)
        async with httpx.AsyncClient(timeout=8.0, follow_redirects=True) as tmp_client:
            return await _do_get(tmp_client)
    except Exception as exc:
        logger.warning("BMKG fetch failed for %s (%s): %s", canonical, adm4, exc)
        return {
            "available": False,
            "source": "BMKG Open Data (api.bmkg.go.id)",
            "city": canonical,
            "adm4": adm4,
            "weather_desc": "Data cuaca BMKG tidak dapat dijangkau",
            "error": str(exc),
            "traffic_impact": {
                "level": "Tidak diketahui",
                "factor_note": "Gagal terhubung ke API BMKG saat ini.",
                "score_modifier": 0.0,
            },
            "forecast": [],
        }


async def fetch_all_sumbar_weather() -> List[Dict[str, Any]]:
    """Fetch BMKG weather for all 4 supported Sumatera Barat cities concurrently."""
    import asyncio

    async with httpx.AsyncClient(timeout=8.0, follow_redirects=True) as client:
        tasks = [fetch_bmkg_weather(city, client=client) for city in SUMBAR_ADM4]
        return list(await asyncio.gather(*tasks))
