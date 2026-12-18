"""Video source definitions and verified public CCTV presets."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Dict, List


class SourceType(str, Enum):
    """Supported video input source types."""

    WEBCAM = "webcam"
    VIDEO_FILE = "video_file"
    STREAM_URL = "stream_url"


@dataclass(frozen=True)
class VideoSourceConfig:
    """Normalized configuration for a video input source."""

    source_type: SourceType
    value: str | int
    label: str = ""
    authorized: bool = True


# Verified public HLS (.m3u8) streams from Diskominfo Kota Solok
# (https://kominfo.solokkota.go.id/showcctv)
PUBLIC_CCTV_PRESETS: List[Dict[str, str]] = [
    {
        "code": "SRY01",
        "name": "Simpang Surya 1 (Kota Solok)",
        "url": "https://cctv.solokkota.go.id/dzangPmUdufLge4NPUBaUcS7hhC4mn/hls/EvK5Hygy0I/wGQCDSehHZ/s.m3u8",
    },
    {
        "code": "SRY02",
        "name": "Simpang Surya 2 (Kota Solok)",
        "url": "https://cctv.solokkota.go.id/dzangPmUdufLge4NPUBaUcS7hhC4mn/hls/EvK5Hygy0I/RRZ8t7eDoj/s.m3u8",
    },
    {
        "code": "TAM01",
        "name": "Kamera 1 Tamkot (Kota Solok)",
        "url": "https://cctv.solokkota.go.id/dzangPmUdufLge4NPUBaUcS7hhC4mn/hls/EvK5Hygy0I/1HeP8CqelC/s.m3u8",
    },
    {
        "code": "DNP01",
        "name": "Simpang Denpal 1 (Kota Solok)",
        "url": "https://cctv.solokkota.go.id/dzangPmUdufLge4NPUBaUcS7hhC4mn/hls/EvK5Hygy0I/d8r3Eiz0HR/s.m3u8",
    },
]

INITIAL_RESEARCH_TARGET: Dict[str, str] = {
    "location": "Simpang Surya 1, Kota Solok, West Sumatra, Indonesia",
    "provider": "CCTV Area Publik Kota Solok (Diskominfo Kota Solok)",
    "official_portal": "https://kominfo.solokkota.go.id/showcctv",
    "public_page_url": "https://atcsindonesia.com/cctv/solok-kota/cctv-simpang-surya-1-uq0676",
    "direct_stream_status": "verified_active_hls",
    "note": (
        "Direct HLS (.m3u8) feed sourced from the official Diskominfo Kota Solok "
        "public CCTV directory."
    ),
}
