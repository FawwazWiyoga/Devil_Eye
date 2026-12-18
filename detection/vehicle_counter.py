"""Per-frame vehicle and road-user counting (distinct from unique object tracking)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List

from detection.detector import DetectionItem
from detection.model_manager import TARGET_TRAFFIC_CLASSES

VEHICLE_CLASSES = ("car", "motorcycle", "bus", "truck", "bicycle")


@dataclass
class FrameCountSummary:
    """Per-frame object counts.

    Note: This represents detections in the current frame only, NOT unique vehicles
    passing through an intersection (which requires multi-object tracking).
    """

    total_vehicles_in_frame: int = 0
    total_detections_in_frame: int = 0
    counts_by_class: Dict[str, int] = field(default_factory=dict)
    is_unique_vehicle_count: bool = False


class VehicleCounter:
    """Counts detected traffic objects per class in the current frame."""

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
