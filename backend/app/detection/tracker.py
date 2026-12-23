"""Zero-dependency lightweight Multi-Object Tracker (IoU + Centroid matching).

Assigns persistent track IDs across frames to distinguish:
- per-frame detection count, vs.
- unique tracked vehicles/persons, plus
- approximate pixel motion speed (stationary vs flowing traffic).
"""

from __future__ import annotations

import math
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Set, Tuple


def _bbox_iou(a: Tuple[float, float, float, float], b: Tuple[float, float, float, float]) -> float:
    ax1, ay1, ax2, ay2 = a
    bx1, by1, bx2, by2 = b
    ix1, iy1 = max(ax1, bx1), max(ay1, by1)
    ix2, iy2 = min(ax2, bx2), min(ay2, by2)
    iw, ih = max(0.0, ix2 - ix1), max(0.0, iy2 - iy1)
    inter = iw * ih
    if inter <= 0.0:
        return 0.0
    area_a = max(0.0, ax2 - ax1) * max(0.0, ay2 - ay1)
    area_b = max(0.0, bx2 - bx1) * max(0.0, by2 - by1)
    union = area_a + area_b - inter
    return inter / union if union > 0.0 else 0.0


def _centroid(box: Tuple[float, float, float, float]) -> Tuple[float, float]:
    return ((box[0] + box[2]) * 0.5, (box[1] + box[3]) * 0.5)


@dataclass
class _Track:
    track_id: int
    class_name: str
    bbox: Tuple[float, float, float, float]
    centroid: Tuple[float, float]
    last_seen_ts: float
    missed_frames: int = 0
    speed_px_s: float = 0.0
    history_len: int = 1


class LightweightTracker:
    """Fast pure-Python IoU tracker requiring no `lap` / C++ compilation."""

    VEHICLE_CLASSES = {"car", "motorcycle", "bus", "truck"}

    def __init__(self, iou_threshold: float = 0.25, max_missed: int = 8) -> None:
        self.iou_threshold = iou_threshold
        self.max_missed = max_missed
        self._next_id = 1
        self._tracks: Dict[int, _Track] = {}
        self._unique_ids_by_class: Dict[str, Set[int]] = {}
        self._frames_updated = 0

    def reset(self) -> None:
        self._next_id = 1
        self._tracks.clear()
        self._unique_ids_by_class.clear()
        self._frames_updated = 0

    def update(
        self, detections: List[Any], timestamp: Optional[float] = None
    ) -> Dict[str, Any]:
        """Update tracker with current frame detections and return live track stats."""
        now = timestamp if timestamp is not None else time.monotonic()
        self._frames_updated += 1

        det_boxes: List[Tuple[str, Tuple[float, float, float, float]]] = []
        for det in detections:
            cname = str(getattr(det, "class_name", "")).lower()
            bbox = getattr(det, "bbox", None)
            if not bbox or len(bbox) != 4:
                continue
            det_boxes.append((cname, (float(bbox[0]), float(bbox[1]), float(bbox[2]), float(bbox[3]))))

        unmatched_tracks = set(self._tracks.keys())
        matched_dets: Set[int] = set()

        # Greedy best-IoU match per same class
        candidates: List[Tuple[float, int, int]] = []
        for t_id, tr in self._tracks.items():
            for d_idx, (cname, box) in enumerate(det_boxes):
                if cname != tr.class_name:
                    continue
                iou = _bbox_iou(tr.bbox, box)
                if iou >= self.iou_threshold:
                    candidates.append((iou, t_id, d_idx))
        candidates.sort(reverse=True, key=lambda x: x[0])

        for _iou, t_id, d_idx in candidates:
            if t_id not in unmatched_tracks or d_idx in matched_dets:
                continue
            cname, box = det_boxes[d_idx]
            tr = self._tracks[t_id]
            new_c = _centroid(box)
            dt = max(1e-3, now - tr.last_seen_ts)
            dist = math.hypot(new_c[0] - tr.centroid[0], new_c[1] - tr.centroid[1])
            inst_speed = dist / dt
            # Exponential smoothing for stable speed estimate
            tr.speed_px_s = (0.6 * tr.speed_px_s) + (0.4 * inst_speed) if tr.history_len > 1 else inst_speed
            tr.bbox = box
            tr.centroid = new_c
            tr.last_seen_ts = now
            tr.missed_frames = 0
            tr.history_len += 1
            unmatched_tracks.remove(t_id)
            matched_dets.add(d_idx)

        # Register new tracks for unmatched detections
        for d_idx, (cname, box) in enumerate(det_boxes):
            if d_idx in matched_dets:
                continue
            tid = self._next_id
            self._next_id += 1
            self._tracks[tid] = _Track(
                track_id=tid,
                class_name=cname,
                bbox=box,
                centroid=_centroid(box),
                last_seen_ts=now,
            )
            self._unique_ids_by_class.setdefault(cname, set()).add(tid)

        # Age unmatched tracks
        for t_id in list(unmatched_tracks):
            tr = self._tracks[t_id]
            tr.missed_frames += 1
            if tr.missed_frames > self.max_missed:
                del self._tracks[t_id]

        return self.get_stats()

    def get_stats(self) -> Dict[str, Any]:
        unique_by_class = {k: len(v) for k, v in self._unique_ids_by_class.items()}
        unique_vehicles = sum(
            unique_by_class.get(cls, 0) for cls in self.VEHICLE_CLASSES
        )
        active_speeds = [
            tr.speed_px_s
            for tr in self._tracks.values()
            if tr.missed_frames == 0 and tr.history_len >= 2
        ]
        avg_speed = round(sum(active_speeds) / len(active_speeds), 1) if active_speeds else 0.0

        if not active_speeds:
            motion_state = "Belum Cukup Frame"
        elif avg_speed < 8.0:
            motion_state = "Diam / Tersendat"
        elif avg_speed < 35.0:
            motion_state = "Melambat"
        else:
            motion_state = "Mengalir Lancar"

        return {
            "active_tracks": sum(1 for t in self._tracks.values() if t.missed_frames == 0),
            "unique_vehicles_total": unique_vehicles,
            "unique_by_class": unique_by_class,
            "avg_speed_px_s": avg_speed,
            "motion_state": motion_state,
            "frames_tracked": self._frames_updated,
        }
