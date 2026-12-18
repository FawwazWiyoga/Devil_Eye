"""Object detection interface and Ultralytics YOLO/RT-DETR implementation."""

from __future__ import annotations

import time
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Dict, List, Tuple

import cv2
import numpy as np

from backend.app.detection.model_manager import ModelManager
from backend.app.utils.logger import get_logger
from backend.app.utils.validators import validate_thresholds

logger = get_logger("detector")

_CLASS_COLORS: Dict[str, Tuple[int, int, int]] = {
    "car": (66, 185, 245),
    "motorcycle": (80, 220, 120),
    "bus": (245, 166, 35),
    "truck": (220, 90, 90),
    "bicycle": (180, 120, 245),
    "person": (235, 210, 70),
}


@dataclass(frozen=True)
class DetectionItem:
    class_id: int
    class_name: str
    confidence: float
    bbox_xyxy: Tuple[int, int, int, int]


@dataclass
class DetectionResult:
    detections: List[DetectionItem] = field(default_factory=list)
    inference_latency_ms: float = 0.0
    error: str = ""


class BaseDetector(ABC):
    @abstractmethod
    def detect(
        self,
        frame: np.ndarray,
        confidence: float = 0.50,
        iou: float = 0.45,
        imgsz: int = 640,
    ) -> DetectionResult:
        """Run object detection on a BGR frame."""

    @abstractmethod
    def draw_detections(
        self, frame: np.ndarray, detections: List[DetectionItem]
    ) -> np.ndarray:
        """Annotate a copy of frame with bounding boxes and labels."""


class UltralyticsDetector(BaseDetector):
    def __init__(
        self,
        model_manager: ModelManager,
        weights: str = "yolo11n.pt",
        device: str = "auto",
        architecture: str = "yolo",
        filter_target_classes: bool = True,
    ) -> None:
        self.model_manager = model_manager
        self.weights = weights
        self.device = device
        self.architecture = architecture
        self.filter_target_classes = filter_target_classes

    def ensure_loaded(self) -> bool:
        if (
            self.model_manager.is_loaded
            and self.model_manager.loaded_weights == self.weights
        ):
            return True
        try:
            self.model_manager.load_model(
                weights=self.weights,
                device=self.device,
                architecture=self.architecture,
            )
            return True
        except Exception as exc:
            logger.error("Failed to load detection model '%s': %s", self.weights, exc)
            return False

    def detect(
        self,
        frame: np.ndarray,
        confidence: float = 0.50,
        iou: float = 0.45,
        imgsz: int = 640,
    ) -> DetectionResult:
        if frame is None or frame.size == 0:
            return DetectionResult(error="Empty frame provided to detector.")

        if not self.ensure_loaded():
            return DetectionResult(error=f"Model '{self.weights}' is not loaded.")

        conf, iou_val = validate_thresholds(confidence, iou)
        model = self.model_manager._model
        target_ids = (
            sorted(self.model_manager.get_target_class_ids())
            if self.filter_target_classes
            else None
        )

        t0 = time.perf_counter()
        try:
            results = model.predict(
                source=frame,
                conf=conf,
                iou=iou_val,
                imgsz=int(imgsz),
                device=self.model_manager.loaded_device,
                classes=target_ids if target_ids else None,
                verbose=False,
            )
        except Exception as exc:
            latency_ms = (time.perf_counter() - t0) * 1000.0
            logger.error("Inference error: %s", exc)
            return DetectionResult(inference_latency_ms=latency_ms, error=str(exc))

        latency_ms = (time.perf_counter() - t0) * 1000.0
        items: List[DetectionItem] = []

        if results:
            res = results[0]
            boxes = getattr(res, "boxes", None)
            if boxes is not None and len(boxes) > 0:
                xyxy_list = boxes.xyxy.cpu().numpy()
                conf_list = boxes.conf.cpu().numpy()
                cls_list = boxes.cls.cpu().numpy()
                names = self.model_manager.model_classes

                for box, score, cid in zip(xyxy_list, conf_list, cls_list):
                    cid_int = int(cid)
                    cname = names.get(cid_int, f"class_{cid_int}").lower()
                    x1, y1, x2, y2 = (
                        int(box[0]),
                        int(box[1]),
                        int(box[2]),
                        int(box[3]),
                    )
                    items.append(
                        DetectionItem(
                            class_id=cid_int,
                            class_name=cname,
                            confidence=float(score),
                            bbox_xyxy=(x1, y1, x2, y2),
                        )
                    )

        return DetectionResult(detections=items, inference_latency_ms=latency_ms)

    def draw_detections(
        self, frame: np.ndarray, detections: List[DetectionItem]
    ) -> np.ndarray:
        annotated = frame.copy()
        h, w = annotated.shape[:2]
        # Scale box thickness and label font size proportionally to frame width
        box_thickness = 1 if w <= 640 else 2
        font_scale = max(0.32, min(0.50, w / 1100.0))

        for det in detections:
            x1, y1, x2, y2 = det.bbox_xyxy
            x1, y1 = max(0, x1), max(0, y1)
            x2, y2 = min(w - 1, x2), min(h - 1, y2)
            color = _CLASS_COLORS.get(det.class_name, (200, 200, 200))
            cv2.rectangle(annotated, (x1, y1), (x2, y2), color, box_thickness)

            label = f"{det.class_name} {det.confidence:.2f}"
            (tw, th), baseline = cv2.getTextSize(
                label, cv2.FONT_HERSHEY_SIMPLEX, font_scale, 1
            )
            pad_x, pad_y = 3, 2
            ly1 = max(0, y1 - th - baseline - pad_y * 2)
            ly2 = min(h, ly1 + th + baseline + pad_y * 2)
            lx2 = min(w, x1 + tw + pad_x * 2)

            # Semi-transparent label background so vehicles behind remain visible
            if lx2 > x1 and ly2 > ly1:
                roi = annotated[ly1:ly2, x1:lx2]
                overlay = np.empty_like(roi)
                overlay[:] = color
                cv2.addWeighted(overlay, 0.55, roi, 0.45, 0, dst=roi)

            cv2.putText(
                annotated,
                label,
                (x1 + pad_x, max(th + 1, ly2 - baseline - pad_y)),
                cv2.FONT_HERSHEY_SIMPLEX,
                font_scale,
                (10, 10, 10),
                1,
                cv2.LINE_AA,
            )
        return annotated
