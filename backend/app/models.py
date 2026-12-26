"""Pydantic schemas for CCTV Vision v2 API and core modules."""

from __future__ import annotations

from enum import Enum
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field


class SourceCategory(str, Enum):
    ATCS_CITY = "atcs_kota"
    TOLL_ROAD = "toll_road"
    NATIONAL_AGGREGATOR = "national_aggregator"
    LOCAL = "local"


class StreamResolutionType(str, Enum):
    HLS = "hls"
    MJPEG = "mjpeg"
    SNAPSHOT = "snapshot"
    MP4 = "mp4"
    IFRAME_EMBED = "iframe_embed"
    DIRECT = "direct"
    UNRESOLVED = "unresolved"


class SourceStatusEnum(str, Enum):
    CONNECTED = "Connected"
    CONNECTING = "Connecting"
    STREAM_UNAVAILABLE = "Stream unavailable"
    INVALID_SOURCE = "Invalid source"
    CONNECTION_TIMEOUT = "Connection timeout"
    STREAM_INTERRUPTED = "Stream interrupted"
    DISCONNECTED = "Disconnected"
    UNRESOLVED = "Unresolved"


class CCTVSourceCreate(BaseModel):
    """Schema for adding a new CCTV source to the registry (worldwide bounds)."""

    id: Optional[str] = None
    name: str = Field(..., min_length=2)
    city: str = Field(..., min_length=2)
    province: str = Field(..., min_length=2)
    country: str = "Indonesia"
    category: SourceCategory = SourceCategory.ATCS_CITY
    portal_url: str = Field(..., min_length=4)
    latitude: float = Field(..., ge=-90.0, le=90.0)
    longitude: float = Field(..., ge=-180.0, le=180.0)
    adapter: str = "generic"
    notes: str = ""
    extra_params: Dict[str, Any] = Field(default_factory=dict)


class CCTVSource(BaseModel):
    """Registered public CCTV source entry."""

    id: str
    name: str
    city: str
    province: str
    country: str = "Indonesia"
    category: SourceCategory
    portal_url: str
    latitude: float
    longitude: float
    adapter: str = "generic"
    notes: str = ""
    extra_params: Dict[str, Any] = Field(default_factory=dict)
    # Runtime status fields
    status: SourceStatusEnum = SourceStatusEnum.DISCONNECTED
    resolution_type: Optional[StreamResolutionType] = None
    resolved_stream_url: Optional[str] = None
    last_checked_utc: Optional[str] = None
    last_error: str = ""


class ResolvedStreamResponse(BaseModel):
    """Output of resolving a portal URL into a playable stream or honest failure."""

    source_id: Optional[str] = None
    portal_url: str
    resolution_type: StreamResolutionType
    resolved_url: Optional[str] = None
    adapter_used: str = "generic"
    http_status: Optional[int] = None
    reachable: bool = False
    message: str = ""
    checked_at_utc: str = ""


class StartStreamRequest(BaseModel):
    """Request to start streaming either a registered source_id or manual input."""

    source_id: Optional[str] = None
    source_type: str = "stream_url"  # stream_url | webcam | video_file
    manual_value: Optional[str] = None
    detection_enabled: bool = True
    confidence_threshold: float = Field(default=0.50, ge=0.05, le=0.95)
    iou_threshold: float = Field(default=0.45, ge=0.05, le=0.95)
    input_resolution: int = Field(default=640, ge=160, le=1280)
    frame_interval: int = Field(default=1, ge=1, le=30)
    model_weights: str = "yolo11n.pt"
    device: str = "auto"


class DetectionConfigUpdate(BaseModel):
    """Live update for detection parameters on the active feed."""

    detection_enabled: bool = True
    confidence_threshold: float = Field(default=0.50, ge=0.05, le=0.95)
    iou_threshold: float = Field(default=0.45, ge=0.05, le=0.95)
    input_resolution: int = Field(default=640, ge=160, le=1280)
    frame_interval: int = Field(default=1, ge=1, le=30)
    model_weights: str = "yolo11n.pt"
    device: str = "auto"


class SystemStatusResponse(BaseModel):
    """Full status payload polled by the responsive dashboard."""

    active_source_id: Optional[str] = None
    active_source_name: str = ""
    is_streaming: bool = False
    connection_status: str = SourceStatusEnum.DISCONNECTED.value
    resolution_type: Optional[str] = None
    resolved_stream_url: Optional[str] = None
    portal_url: Optional[str] = None
    diagnostics: Dict[str, Any] = Field(default_factory=dict)
    performance: Optional[Dict[str, Any]] = None
    counts: Dict[str, Any] = Field(default_factory=dict)
    tracker_stats: Dict[str, Any] = Field(default_factory=dict)
    supported_classes: List[str] = Field(default_factory=list)
    detection_config: Dict[str, Any] = Field(default_factory=dict)
    registry_summary: Dict[str, Any] = Field(default_factory=dict)
    logs: List[Dict[str, str]] = Field(default_factory=list)


class AIChatRequest(BaseModel):
    """User query for the Qwen3-VL-8B-Instruct Explainable AI & BMKG assistant."""

    question: str = Field(..., min_length=1, max_length=1000)
    city: Optional[str] = None
    session_id: str = "default"


class WatchlistAddRequest(BaseModel):
    """Add any global or local camera to the operator's Kamera Pengawasan collection."""

    source_id: str
    name: str
    city: str
    country: str = "Indonesia"
    portal_url: str = ""
    resolution_type: str = ""
    resolved_stream_url: str = ""


class VaultCreateRequest(BaseModel):
    """Save an analytical record inside the internal Vault."""

    title: str = Field(..., min_length=2, max_length=200)
    category: str = "analysis"
    source_id: str = ""
    source_name: str = ""
    city: str = ""
    country: str = "Indonesia"
    status: str = ""
    density_score: float = 0.0
    vehicle_count: int = 0
    person_count: int = 0
    weather_desc: str = ""
    model_used: str = ""
    summary: str = ""
    payload: Dict[str, Any] = Field(default_factory=dict)
