"""Object detection interface and Ultralytics YOLO/RT-DETR implementation."""

from __future__ import annotations

import time
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Dict, List, Tuple

import cv2
import numpy as np

from detection.model_manager import ModelManager
from utils.logger import get_logger
from utils.validators import validate_thresholds

logger = get_logger("detector")

# Distinct BGR colors for target classes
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
    """Single object detection result."""

    class_id: int
    class_name: str
    confidence: float
    bbox_xyxy: Tuple[int, int, int, int]


@dataclass
class DetectionResult:
    """Output of running detection on a single frame."""

    detections: List[DetectionItem] = field(default_factory=list)
    inference_latency_ms: float = 0.0
    error: str = ""


class BaseDetector(ABC):
    """Abstract detector interface so architectures remain replaceable."""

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
        """Return a copy of frame annotated with bounding boxes, labels, and scores."""


class UltralyticsDetector(BaseDetector):
    """Object detector backed by Ultralytics models (YOLO, RT-DETR, etc.)."""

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
        """Load the model if not already loaded."""
        if self.model_manager.is_loaded and self.model_manager.loaded_weights == self.weights:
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
                    x1, y1, x2, y2 = (int(box[0]), int(box[1]), int(box[2]), int(box[3]))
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
        for det in detections:
            x1, y1, x2, y2 = det.bbox_xyxy
            color = _CLASS_COLORS.get(det.class_name, (200, 200, 200))
            cv2.rectangle(annotated, (x1, y1), (x2, y2), color, 2)

            label = f"{det.class_name} {det.confidence:.2f}"
            (tw, th), baseline = cv2.getTextSize(
                label, cv2.FONT_HERSHEY_SIMPLEX, 0.55, 1
            )
            label_y1 = max(0, y1 - th - baseline - 6)
            cv2.rectangle(
                annotated,
                (x1, label_y1),
                (x1 + tw + 8, y1),
                color,
                -1,
            )
            cv2.putText(
                annotated,
                label,
                (x1 + 4, max(th + 2, y1 - 4)),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.55,
                (15, 15, 15),
                1,
                cv2.LINE_AA,
            )
        return annotated
