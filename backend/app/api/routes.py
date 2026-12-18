"""FastAPI REST & MJPEG streaming endpoints for CCTV Vision v2."""

from __future__ import annotations

import asyncio
from datetime import datetime
from typing import Any, Dict, List, Optional

import cv2
from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import StreamingResponse

from backend.app.config import AppSettings, ExperimentConfig
from backend.app.core.frame_processor import FrameProcessor, ProcessedFrameOutput
from backend.app.core.performance_monitor import PerformanceMonitor
from backend.app.core.source_registry import SourceRegistry
from backend.app.core.stream_manager import SourceInputType, StreamManager, VideoSourceInput
from backend.app.core.stream_resolver import StreamResolver
from backend.app.core.video_reader import VideoReader
from backend.app.detection.detector import UltralyticsDetector
from backend.app.detection.model_manager import ModelManager
from backend.app.detection.vehicle_counter import FrameCountSummary, VehicleCounter
from backend.app.models import (
    CCTVSource,
    CCTVSourceCreate,
    DetectionConfigUpdate,
    ResolvedStreamResponse,
    SourceStatusEnum,
    StartStreamRequest,
    StreamResolutionType,
    SystemStatusResponse,
)
from backend.app.utils.logger import get_logger, get_recent_logs, sanitize_url

logger = get_logger("api")


class AppStateManager:
    """Holds singleton runtime components for the active feed and registry."""

    def __init__(self, settings: AppSettings) -> None:
        self.settings = settings
        self.registry = SourceRegistry(settings.sources_file)
        self.resolver = StreamResolver(
            timeout_sec=settings.resolver_timeout_sec,
            min_interval_sec=settings.resolver_min_interval_sec,
        )
        self.stream_manager = StreamManager(
            connect_timeout_sec=settings.connect_timeout_sec,
            read_timeout_sec=settings.read_timeout_sec,
            max_reconnect_attempts=settings.max_reconnect_attempts,
            reconnect_backoff_sec=settings.reconnect_backoff_sec,
        )
        self.video_reader = VideoReader(self.stream_manager, auto_reconnect=True)
        self.model_manager = ModelManager(models_dir=settings.models_dir)
        self.detector = UltralyticsDetector(
            model_manager=self.model_manager,
            weights=settings.model_name,
            device=settings.device,
        )
        self.counter = VehicleCounter()
        self.perf_monitor = PerformanceMonitor()
        self.processor = FrameProcessor(
            stream_manager=self.stream_manager,
            video_reader=self.video_reader,
            detector=self.detector,
            counter=self.counter,
            performance_monitor=self.perf_monitor,
        )

        self.active_source_id: Optional[str] = None
        self.active_source_name: str = ""
        self.active_portal_url: Optional[str] = None
        self.active_resolution_type: Optional[str] = None
        self.active_resolved_url: Optional[str] = None
        self.is_streaming: bool = False
        self.last_output: Optional[ProcessedFrameOutput] = None

        self.detection_config: Dict[str, Any] = {
            "detection_enabled": True,
            "confidence_threshold": settings.confidence_threshold,
            "iou_threshold": settings.iou_threshold,
            "input_resolution": settings.input_resolution,
            "frame_interval": settings.frame_interval,
            "model_weights": settings.model_name,
            "device": settings.device,
        }

    def stop_active(self) -> None:
        self.is_streaming = False
        self.video_reader.stop()
        self.stream_manager.release()
        if self.active_source_id:
            src = self.registry.get(self.active_source_id)
            if src and src.status == SourceStatusEnum.CONNECTED:
                self.registry.update_runtime_status(
                    self.active_source_id, status=SourceStatusEnum.DISCONNECTED
                )


def create_router(state: AppStateManager) -> APIRouter:
    router = APIRouter(prefix="/api", tags=["cctv-vision"])

    @router.get("/health")
    async def health() -> Dict[str, Any]:
        return {"status": "ok", "registry": state.registry.summary()}

    @router.get("/sources", response_model=List[CCTVSource])
    async def list_sources(
        province: Optional[str] = Query(default=None),
        city: Optional[str] = Query(default=None),
        category: Optional[str] = Query(default=None),
        status: Optional[str] = Query(default=None),
        search: Optional[str] = Query(default=None),
    ) -> List[CCTVSource]:
        return state.registry.query(
            province=province,
            city=city,
            category=category,
            status=status,
            search=search,
        )

    @router.post("/sources", response_model=CCTVSource, status_code=201)
    async def add_source(payload: CCTVSourceCreate) -> CCTVSource:
        return state.registry.add_source(payload, persist=True)

    @router.post("/sources/{source_id}/resolve", response_model=ResolvedStreamResponse)
    async def resolve_source(source_id: str) -> ResolvedStreamResponse:
        src = state.registry.get(source_id)
        if src is None:
            raise HTTPException(status_code=404, detail=f"Source '{source_id}' not found.")

        res = await state.resolver.resolve(
            portal_url=src.portal_url,
            adapter_name=src.adapter,
            extra_params=src.extra_params,
            source_id=src.id,
        )
        new_status = (
            SourceStatusEnum.DISCONNECTED
            if res.resolution_type != StreamResolutionType.UNRESOLVED
            else SourceStatusEnum.UNRESOLVED
        )
        state.registry.update_runtime_status(
            source_id=src.id,
            status=new_status,
            resolution_type=res.resolution_type,
            resolved_stream_url=res.resolved_url,
            last_checked_utc=res.checked_at_utc,
            last_error="" if res.resolution_type != StreamResolutionType.UNRESOLVED else res.message,
        )
        return res

    @router.post("/sources/check-all")
    async def check_all_sources() -> Dict[str, Any]:
        results: List[ResolvedStreamResponse] = []
        for src in state.registry.list_all():
            res = await state.resolver.resolve(
                portal_url=src.portal_url,
                adapter_name=src.adapter,
                extra_params=src.extra_params,
                source_id=src.id,
            )
            new_status = (
                SourceStatusEnum.DISCONNECTED
                if res.resolution_type != StreamResolutionType.UNRESOLVED
                else SourceStatusEnum.UNRESOLVED
            )
            state.registry.update_runtime_status(
                source_id=src.id,
                status=new_status,
                resolution_type=res.resolution_type,
                resolved_stream_url=res.resolved_url,
                last_checked_utc=res.checked_at_utc,
                last_error="" if res.resolution_type != StreamResolutionType.UNRESOLVED else res.message,
            )
            results.append(res)
        return {"summary": state.registry.summary(), "results": results}

    @router.post("/stream/start")
    async def start_stream(req: StartStreamRequest) -> Dict[str, Any]:
        state.stop_active()
        state.perf_monitor.reset()
        state.processor.reset()
        state.last_output = None

        state.detection_config.update(
            {
                "detection_enabled": req.detection_enabled,
                "confidence_threshold": req.confidence_threshold,
                "iou_threshold": req.iou_threshold,
                "input_resolution": req.input_resolution,
                "frame_interval": req.frame_interval,
                "model_weights": req.model_weights,
                "device": req.device,
            }
        )
        state.detector.weights = req.model_weights
        state.detector.device = req.device
        state.detector.architecture = (
            "rtdetr" if req.model_weights.startswith("rtdetr") else "yolo"
        )

        # Case 1: Registered public CCTV source from the map/registry
        if req.source_id:
            src = state.registry.get(req.source_id)
            if src is None:
                raise HTTPException(status_code=404, detail=f"Source '{req.source_id}' not found.")

            state.active_source_id = src.id
            state.active_source_name = src.name
            state.active_portal_url = src.portal_url

            state.registry.update_runtime_status(src.id, status=SourceStatusEnum.CONNECTING)
            res = await state.resolver.resolve(
                portal_url=src.portal_url,
                adapter_name=src.adapter,
                extra_params=src.extra_params,
                source_id=src.id,
            )
            state.active_resolution_type = res.resolution_type.value
            state.active_resolved_url = res.resolved_url

            if res.resolution_type == StreamResolutionType.UNRESOLVED or not res.resolved_url:
                state.registry.update_runtime_status(
                    src.id,
                    status=SourceStatusEnum.UNRESOLVED,
                    resolution_type=StreamResolutionType.UNRESOLVED,
                    resolved_stream_url=None,
                    last_checked_utc=res.checked_at_utc,
                    last_error=res.message,
                )
                return {
                    "started": False,
                    "status": SourceStatusEnum.UNRESOLVED.value,
                    "resolution_type": res.resolution_type.value,
                    "portal_url": src.portal_url,
                    "message": res.message,
                }

            if res.resolution_type == StreamResolutionType.IFRAME_EMBED:
                state.registry.update_runtime_status(
                    src.id,
                    status=SourceStatusEnum.CONNECTED,
                    resolution_type=res.resolution_type,
                    resolved_stream_url=res.resolved_url,
                    last_checked_utc=res.checked_at_utc,
                    last_error="",
                )
                return {
                    "started": True,
                    "status": SourceStatusEnum.CONNECTED.value,
                    "resolution_type": res.resolution_type.value,
                    "resolved_url": res.resolved_url,
                    "portal_url": src.portal_url,
                    "message": res.message,
                }

            src_input = VideoSourceInput(
                source_type=SourceInputType.STREAM_URL,
                value=res.resolved_url,
                label=src.name,
                resolution_method=f"{res.adapter_used}:{res.resolution_type.value}",
            )
            ok = await asyncio.to_thread(state.stream_manager.connect, src_input)
            if ok:
                state.video_reader.start()
                state.is_streaming = True
                state.registry.update_runtime_status(
                    src.id,
                    status=SourceStatusEnum.CONNECTED,
                    resolution_type=res.resolution_type,
                    resolved_stream_url=res.resolved_url,
                    last_checked_utc=res.checked_at_utc,
                    last_error="",
                )
            else:
                state.registry.update_runtime_status(
                    src.id,
                    status=state.stream_manager.status,
                    resolution_type=res.resolution_type,
                    resolved_stream_url=res.resolved_url,
                    last_checked_utc=res.checked_at_utc,
                    last_error=state.stream_manager.diagnostics.last_error,
                )
            return {
                "started": ok,
                "status": state.stream_manager.status.value,
                "resolution_type": res.resolution_type.value,
                "resolved_url": sanitize_url(res.resolved_url),
                "portal_url": src.portal_url,
                "message": state.stream_manager.diagnostics.last_error or res.message,
            }

        # Case 2: Manual webcam, local video file, or authorized direct stream URL
        val = (req.manual_value or "").strip()
        stype = SourceInputType(req.source_type)
        state.active_source_id = None
        state.active_source_name = (
            f"Webcam #{val}" if stype == SourceInputType.WEBCAM else (val or stype.value)
        )
        state.active_portal_url = val if stype == SourceInputType.STREAM_URL else None
        state.active_resolution_type = StreamResolutionType.DIRECT.value
        state.active_resolved_url = val

        src_input = VideoSourceInput(
            source_type=stype,
            value=int(val) if stype == SourceInputType.WEBCAM and val.isdigit() else val,
            label=state.active_source_name,
            resolution_method=f"manual:{stype.value}",
        )
        ok = await asyncio.to_thread(state.stream_manager.connect, src_input)
        if ok:
            state.video_reader.start()
            state.is_streaming = True
        return {
            "started": ok,
            "status": state.stream_manager.status.value,
            "resolution_type": state.active_resolution_type,
            "message": state.stream_manager.diagnostics.last_error or "Connected.",
        }

    @router.post("/stream/stop")
    async def stop_stream() -> Dict[str, Any]:
        state.stop_active()
        return {"stopped": True, "status": state.stream_manager.status.value}

    @router.post("/stream/reconnect")
    async def reconnect_stream() -> Dict[str, Any]:
        state.video_reader.stop()
        ok = await asyncio.to_thread(state.stream_manager.reconnect)
        if ok:
            state.video_reader.start()
            state.is_streaming = True
        else:
            state.is_streaming = False
        return {
            "reconnected": ok,
            "status": state.stream_manager.status.value,
            "message": state.stream_manager.diagnostics.last_error,
        }

    @router.post("/detection/config")
    async def update_detection_config(cfg: DetectionConfigUpdate) -> Dict[str, Any]:
        state.detection_config.update(cfg.model_dump())
        state.detector.weights = cfg.model_weights
        state.detector.device = cfg.device
        state.detector.architecture = (
            "rtdetr" if cfg.model_weights.startswith("rtdetr") else "yolo"
        )
        return {"updated": True, "detection_config": state.detection_config}

    @router.get("/stream/mjpeg")
    async def stream_mjpeg() -> StreamingResponse:
        async def _frame_generator():
            while state.is_streaming and state.video_reader.is_running:
                cfg = state.detection_config
                out = await asyncio.to_thread(
                    state.processor.process_latest,
                    bool(cfg["detection_enabled"]),
                    float(cfg["confidence_threshold"]),
                    float(cfg["iou_threshold"]),
                    int(cfg["input_resolution"]),
                    int(cfg["frame_interval"]),
                )
                if out is not None:
                    state.last_output = out
                    ok_enc, buf = cv2.imencode(
                        ".jpg", out.frame_bgr, [int(cv2.IMWRITE_JPEG_QUALITY), 80]
                    )
                    if ok_enc:
                        yield (
                            b"--frame\r\n"
                            b"Content-Type: image/jpeg\r\n\r\n"
                            + buf.tobytes()
                            + b"\r\n"
                        )
                else:
                    await asyncio.sleep(0.01)

        return StreamingResponse(
            _frame_generator(),
            media_type="multipart/x-mixed-replace; boundary=frame",
        )

    @router.get("/status", response_model=SystemStatusResponse)
    async def get_status() -> SystemStatusResponse:
        diag = state.stream_manager.diagnostics.to_dict()
        last_out = state.last_output
        perf = last_out.performance.to_dict() if last_out else None
        counts = (
            last_out.count_summary.to_dict()
            if last_out
            else FrameCountSummary().to_dict()
        )
        logs = [
            {
                "timestamp": e.timestamp,
                "level": e.level,
                "logger": e.logger_name,
                "message": e.message,
            }
            for e in get_recent_logs(limit=40)
        ]

        conn_status = state.stream_manager.status.value
        if state.active_source_id:
            src = state.registry.get(state.active_source_id)
            if src is not None and not state.is_streaming:
                conn_status = src.status.value

        return SystemStatusResponse(
            active_source_id=state.active_source_id,
            active_source_name=state.active_source_name,
            is_streaming=state.is_streaming,
            connection_status=conn_status,
            resolution_type=state.active_resolution_type,
            resolved_stream_url=(
                sanitize_url(state.active_resolved_url)
                if state.active_resolved_url
                else None
            ),
            portal_url=state.active_portal_url,
            diagnostics=diag,
            performance=perf,
            counts=counts,
            supported_classes=state.model_manager.get_supported_target_classes(),
            detection_config=state.detection_config,
            registry_summary=state.registry.summary(),
            logs=logs,
        )

    @router.post("/experiments/export-csv")
    async def export_csv(experiment_name: str = "baseline_vehicle_detection") -> Dict[str, Any]:
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        out_path = state.settings.experiments_dir / f"{experiment_name}_{stamp}.csv"
        saved = state.perf_monitor.export_csv(out_path)
        if not saved:
            return {"exported": False, "message": "No performance metrics recorded yet."}
        return {"exported": True, "file": saved.name}

    @router.post("/experiments/save-log")
    async def save_experiment_log(
        experiment_name: str = "baseline_vehicle_detection",
    ) -> Dict[str, Any]:
        cfg = state.detection_config
        exp_cfg = ExperimentConfig(
            experiment_name=experiment_name,
            source_id=state.active_source_id or "manual",
            source_type=state.stream_manager.diagnostics.source_type,
            model_architecture=(
                "rtdetr" if str(cfg["model_weights"]).startswith("rtdetr") else "yolo"
            ),
            model_weights=str(cfg["model_weights"]),
            confidence_threshold=float(cfg["confidence_threshold"]),
            iou_threshold=float(cfg["iou_threshold"]),
            input_resolution=int(cfg["input_resolution"]),
            frame_processing_interval=int(cfg["frame_interval"]),
            device=str(cfg["device"]),
        )
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        reg_summary = state.registry.summary()
        saved = state.perf_monitor.export_experiment_log(
            output_dir=state.settings.experiments_dir,
            experiment_id=f"{experiment_name}_{stamp}",
            model_name=str(cfg["model_weights"]),
            configuration=exp_cfg.to_dict(),
            source_type=state.stream_manager.diagnostics.source_type,
            source_id=state.active_source_id or "manual",
            resolver_status=state.active_resolution_type,
            registry_success_rate_pct=reg_summary.get("resolver_success_rate_pct"),
        )
        if not saved:
            return {"saved": False, "message": "No performance metrics recorded yet."}
        return {"saved": True, "file": saved.name}

    return router
