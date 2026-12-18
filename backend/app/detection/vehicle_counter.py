"""Per-frame vehicle and road-user counting (distinct from unique object tracking)."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List

from backend.app.detection.detector import DetectionItem
from backend.app.detection.model_manager import TARGET_TRAFFIC_CLASSES

VEHICLE_CLASSES = ("car", "motorcycle", "bus", "truck", "bicycle")


@dataclass
class FrameCountSummary:
    total_vehicles_in_frame: int = 0
    total_detections_in_frame: int = 0
    counts_by_class: Dict[str, int] = field(default_factory=dict)
    is_unique_vehicle_count: bool = False

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


class VehicleCounter:
    def count(self, detections: List[DetectionItem]) -> FrameCountSummary:
        counts: Dict[str, int] = {cls_name: 0 for cls_name in TARGET_TRAFFIC_CLASSES}
        for det in detections:
            cname = det.class_name.lower()
            counts[cname] = counts.get(cname, 0) + 1

        total_vehicles = sum(counts.get(v, 0) for v in VEHICLE_CLASSES)
        total_all = len(detections)

        return FrameCountSummary(
            total_vehicles_in_frame=total_vehicles,
            total_detections_in_frame=total_all,
            counts_by_class=counts,
            is_unique_vehicle_count=False,
        )
