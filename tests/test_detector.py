"""Tests for ModelManager, UltralyticsDetector, and VehicleCounter."""

import numpy as np

from detection.detector import DetectionItem, UltralyticsDetector
from detection.model_manager import ModelManager
from detection.vehicle_counter import VehicleCounter


def test_vehicle_counter_distinguishes_per_frame_from_unique() -> None:
    counter = VehicleCounter()
    detections = [
        DetectionItem(2, "car", 0.91, (10, 10, 50, 50)),
        DetectionItem(2, "car", 0.85, (60, 10, 110, 50)),
        DetectionItem(3, "motorcycle", 0.78, (120, 20, 150, 70)),
        DetectionItem(0, "person", 0.82, (200, 30, 220, 90)),
    ]
    summary = counter.count(detections)
    assert summary.total_vehicles_in_frame == 3
    assert summary.total_detections_in_frame == 4
    assert summary.counts_by_class["car"] == 2
    assert summary.counts_by_class["motorcycle"] == 1
    assert summary.counts_by_class["person"] == 1
    assert summary.counts_by_class["bus"] == 0
    assert summary.is_unique_vehicle_count is False


def test_model_manager_supported_classes_honest_reporting(tmp_path) -> None:
    mm = ModelManager(models_dir=tmp_path)
    mm._model_classes = {0: "person", 2: "car", 5: "bus"}
    supported = mm.get_supported_target_classes()
    assert supported == ["car", "bus", "person"]
    assert "truck" not in supported
    assert mm.get_target_class_ids() == {0, 2, 5}


def test_detector_handles_empty_frame_safely(tmp_path) -> None:
    mm = ModelManager(models_dir=tmp_path)
    detector = UltralyticsDetector(model_manager=mm, weights="yolo11n.pt")
    empty = np.array([], dtype=np.uint8)
    res = detector.detect(empty)
    assert res.error != ""
    assert res.detections == []
