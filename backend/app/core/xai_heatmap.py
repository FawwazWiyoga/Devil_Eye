"""Visual Explainable AI (XAI) spatial density heatmap generator."""

from __future__ import annotations

from typing import Dict, List, Any

import cv2
import numpy as np

# PCU-aligned weights so heavy vehicles highlight congestion zones more strongly
_HEAT_WEIGHTS: Dict[str, float] = {
    "bus": 1.0,
    "truck": 1.0,
    "car": 0.75,
    "motorcycle": 0.45,
    "bicycle": 0.35,
    "person": 0.25,
}


def generate_density_heatmap(
    frame_bgr: np.ndarray, detections: List[Any], alpha: float = 0.42
) -> np.ndarray:
    """Overlay a Gaussian spatial density heatmap derived from YOLO detections.

    Shows visually *where* vehicles and people concentrate on the road.
    """
    h, w = frame_bgr.shape[:2]
    acc = np.zeros((h, w), dtype=np.float32)

    for det in detections:
        bbox = getattr(det, "bbox", None)
        if not bbox or len(bbox) != 4:
            continue
        x1, y1, x2, y2 = [int(round(v)) for v in bbox]
        x1, x2 = max(0, min(w - 1, x1)), max(0, min(w - 1, x2))
        y1, y2 = max(0, min(h - 1, y1)), max(0, min(h - 1, y2))
        if x2 <= x1 or y2 <= y1:
            continue

        cx = int((x1 + x2) * 0.5)
        cy = int((y1 + y2) * 0.5)
        radius = max(18, int(max(x2 - x1, y2 - y1) * 0.9))
        weight = _HEAT_WEIGHTS.get(str(getattr(det, "class_name", "")).lower(), 0.3)

        # Draw soft radial peak onto accumulator
        cv2.circle(acc, (cx, cy), radius, float(weight), thickness=-1)

    if acc.max() > 0:
        ksize = max(31, (min(h, w) // 10) | 1)
        acc = cv2.GaussianBlur(acc, (ksize, ksize), 0)
        norm = np.clip((acc / acc.max()) * 255.0, 0, 255).astype(np.uint8)
        colored = cv2.applyColorMap(norm, cv2.COLORMAP_INFERNO)
        mask = (norm > 18)[..., None]
        blended = cv2.addWeighted(frame_bgr, 1.0 - alpha, colored, alpha, 0)
        out = np.where(mask, blended, frame_bgr)
        return out.astype(np.uint8)

    return frame_bgr.copy()
