"""Model loading, caching, device resolution, and class-definition inspection."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Optional, Set

from utils.logger import get_logger

logger = get_logger("model_manager")

TARGET_TRAFFIC_CLASSES = ("car", "motorcycle", "bus", "truck", "bicycle", "person")


def resolve_device(requested_device: str = "auto") -> str:
    """Resolve 'auto', 'cpu', or 'cuda' safely based on PyTorch availability."""
    req = (requested_device or "auto").strip().lower()
    if req == "cpu":
        return "cpu"
    try:
        import torch

        if req == "auto":
            return "cuda:0" if torch.cuda.is_available() else "cpu"
        if req.startswith("cuda") and torch.cuda.is_available():
            return req
        if req.startswith("cuda") and not torch.cuda.is_available():
            logger.warning("CUDA requested but not available; falling back to CPU.")
            return "cpu"
    except Exception as exc:
        logger.warning("Device check failed (%s); falling back to CPU.", exc)
        return "cpu"
    return "cpu"


class ModelManager:
    """Loads and caches Ultralytics-compatible detection models once per weights/device."""

    def __init__(self, models_dir: Path | str = "models") -> None:
        self.models_dir = Path(models_dir)
        self.models_dir.mkdir(parents=True, exist_ok=True)
        self._model: Optional[Any] = None
        self._loaded_weights: Optional[str] = None
        self._loaded_device: str = "cpu"
        self._model_classes: Dict[int, str] = {}

    @property
    def is_loaded(self) -> bool:
        return self._model is not None

    @property
    def loaded_weights(self) -> Optional[str]:
        return self._loaded_weights

    @property
    def loaded_device(self) -> str:
        return self._loaded_device

    @property
    def model_classes(self) -> Dict[int, str]:
        return dict(self._model_classes)

    def get_supported_target_classes(self) -> List[str]:
        """Return only target classes actually present in the loaded model's class map."""
        available = {name.lower() for name in self._model_classes.values()}
        return [cls_name for cls_name in TARGET_TRAFFIC_CLASSES if cls_name in available]

    def get_target_class_ids(self) -> Set[int]:
        """Return integer class IDs matching TARGET_TRAFFIC_CLASSES in the loaded model."""
        target_set = set(TARGET_TRAFFIC_CLASSES)
        return {
            int(cid)
            for cid, cname in self._model_classes.items()
            if str(cname).lower() in target_set
        }

    def load_model(
        self, weights: str = "yolo11n.pt", device: str = "auto", architecture: str = "yolo"
    ) -> Any:
        """Load an Ultralytics model once and reuse it across inference calls."""
        resolved_device = resolve_device(device)
        if (
            self._model is not None
            and self._loaded_weights == weights
            and self._loaded_device == resolved_device
        ):
            return self._model

        local_candidate = self.models_dir / weights
        weights_ref = str(local_candidate) if local_candidate.exists() else weights

        logger.info(
            "Loading %s model '%s' on device '%s'...",
            architecture,
            weights_ref,
            resolved_device,
        )

        if architecture.lower() == "rtdetr":
            from ultralytics import RTDETR

            model = RTDETR(weights_ref)
        else:
            from ultralytics import YOLO

            model = YOLO(weights_ref)

        names_raw = getattr(model, "names", {}) or {}
        if isinstance(names_raw, list):
            self._model_classes = {i: str(n) for i, n in enumerate(names_raw)}
        else:
            self._model_classes = {int(k): str(v) for k, v in names_raw.items()}

        self._model = model
        self._loaded_weights = weights
        self._loaded_device = resolved_device

        supported = self.get_supported_target_classes()
        logger.info(
            "Model loaded (%d classes). Supported target classes: %s",
            len(self._model_classes),
            ", ".join(supported) if supported else "none",
        )
        return self._model
