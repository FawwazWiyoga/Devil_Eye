"""Application and experiment configuration management."""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Dict

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent
load_dotenv(PROJECT_ROOT / ".env")


def _parse_bool(value: str | None, default: bool = False) -> bool:
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


@dataclass
class AppSettings:
    """Global application settings loaded from environment variables."""

    default_source_type: str = field(
        default_factory=lambda: os.getenv("CCTV_DEFAULT_SOURCE_TYPE", "video_file")
    )
    webcam_index: int = field(
        default_factory=lambda: int(os.getenv("CCTV_WEBCAM_INDEX", "0"))
    )
    local_video_path: str = field(
        default_factory=lambda: os.getenv("CCTV_LOCAL_VIDEO_PATH", "")
    )
    authorized_stream_url: str = field(
        default_factory=lambda: os.getenv("CCTV_AUTHORIZED_STREAM_URL", "")
    )
    confidence_threshold: float = field(
        default_factory=lambda: float(os.getenv("CCTV_CONFIDENCE_THRESHOLD", "0.50"))
    )
    iou_threshold: float = field(
        default_factory=lambda: float(os.getenv("CCTV_IOU_THRESHOLD", "0.45"))
    )
    input_resolution: int = field(
        default_factory=lambda: int(os.getenv("CCTV_INPUT_RESOLUTION", "640"))
    )
    frame_interval: int = field(
        default_factory=lambda: int(os.getenv("CCTV_FRAME_INTERVAL", "1"))
    )
    device: str = field(default_factory=lambda: os.getenv("CCTV_DEVICE", "auto"))
    model_name: str = field(
        default_factory=lambda: os.getenv("CCTV_MODEL_NAME", "yolo11n.pt")
    )
    # Privacy & Data Governance: never save raw CCTV footage by default
    allow_frame_recording: bool = field(
        default_factory=lambda: _parse_bool(
            os.getenv("CCTV_ALLOW_FRAME_RECORDING"), default=False
        )
    )
    log_level: str = field(default_factory=lambda: os.getenv("CCTV_LOG_LEVEL", "INFO"))

    logs_dir: Path = field(default_factory=lambda: PROJECT_ROOT / "logs")
    models_dir: Path = field(default_factory=lambda: PROJECT_ROOT / "models")
    experiments_dir: Path = field(default_factory=lambda: PROJECT_ROOT / "experiments")

    # Connection & reconnection tuning
    connect_timeout_sec: float = 10.0
    read_timeout_sec: float = 5.0
    max_reconnect_attempts: int = 5
    reconnect_backoff_sec: float = 2.0


@dataclass
class ExperimentConfig:
    """Reproducible research experiment configuration."""

    experiment_name: str = "baseline_vehicle_detection"
    source_type: str = "video_file"
    source_label: str = "local_sample"
    model_architecture: str = "yolo"
    model_weights: str = "yolo11n.pt"
    confidence_threshold: float = 0.50
    iou_threshold: float = 0.45
    input_resolution: int = 640
    frame_processing_interval: int = 1
    device: str = "auto"

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    def save_json(self, output_dir: Path) -> Path:
        output_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        out_path = output_dir / f"{self.experiment_name}_{stamp}.json"
        out_path.write_text(json.dumps(self.to_dict(), indent=2), encoding="utf-8")
        return out_path
