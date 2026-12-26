"""FastAPI REST & MJPEG streaming endpoints for CCTV Vision v2."""

from __future__ import annotations

import asyncio
import base64
import csv
import io
import json
from datetime import datetime
from typing import Any, Dict, List, Optional
from urllib.parse import quote, urljoin, urlparse

import cv2
import httpx
from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import Response, StreamingResponse

from backend.app.config import AppSettings, ExperimentConfig
from backend.app.core.explainable_ai import analyze_traffic_state, answer_user_question
from backend.app.core.frame_processor import FrameProcessor, ProcessedFrameOutput
from backend.app.core.global_sync import sync_global_sources
from backend.app.core.history_store import TrafficHistoryStore
from backend.app.core.ollama_client import LocalOllamaClient
from backend.app.core.performance_monitor import PerformanceMonitor
from backend.app.core.source_registry import SourceRegistry
from backend.app.core.stream_manager import SourceInputType, StreamManager, VideoSourceInput
from backend.app.core.stream_resolver import USER_AGENT, StreamResolver
from backend.app.core.sumbar_sync import sync_sumbar_sources
from backend.app.core.video_reader import VideoReader
from backend.app.core.vlm_engine import (
    Qwen3VLEngine,
    encode_compact_frame,
    sample_temporal_frames,
)
from backend.app.core.weather_bmkg import fetch_all_sumbar_weather, fetch_bmkg_weather
from backend.app.core.xai_heatmap import generate_density_heatmap
from backend.app.detection.detector import UltralyticsDetector
from backend.app.detection.model_manager import ModelManager
from backend.app.detection.tracker import LightweightTracker
from backend.app.detection.vehicle_counter import FrameCountSummary, VehicleCounter
from backend.app.models import (
    AIChatRequest,
    CCTVSource,
    CCTVSourceCreate,
    DetectionConfigUpdate,
    ResolvedStreamResponse,
    SourceStatusEnum,
    StartStreamRequest,
    StreamResolutionType,
    SystemStatusResponse,
    VaultCreateRequest,
    WatchlistAddRequest,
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
        self.tracker = LightweightTracker()
        self.history_store = TrafficHistoryStore(settings.experiments_dir / "traffic_history.db")
        self.ollama_client = LocalOllamaClient()
        self.vlm_engine = Qwen3VLEngine()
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
        # Shared async HTTP client for fast, pooled HLS proxy requests
        self._proxy_client: Optional[httpx.AsyncClient] = None

    def get_proxy_client(self) -> httpx.AsyncClient:
        if self._proxy_client is None or self._proxy_client.is_closed:
            self._proxy_client = httpx.AsyncClient(
                timeout=12.0,
                headers={"User-Agent": USER_AGENT},
                follow_redirects=True,
                limits=httpx.Limits(max_connections=40, max_keepalive_connections=20),
            )
        return self._proxy_client

    async def close_async(self) -> None:
        if self._proxy_client is not None and not self._proxy_client.is_closed:
            await self._proxy_client.aclose()
            self._proxy_client = None

    def is_allowed_hls_host(self, url: str) -> bool:
        """Restrict HLS proxy strictly to public hosts present in the source registry."""
        parsed = urlparse(url)
        if parsed.scheme not in {"http", "https"} or not parsed.hostname:
            return False
        host = parsed.hostname.lower()
        allowed_hosts = {
            "streamcctv.padang.go.id",
            "hls.bukittinggikota.go.id",
            "cctv.bukittinggikota.go.id",
            "cctv.solokkota.go.id",
            "kominfo.solokkota.go.id",
            "live.pesisirselatankab.go.id",
            "cctv.pesisirselatankab.go.id",
        }
        for src in self.registry.list_all():
            for candidate in (src.portal_url, src.resolved_stream_url or ""):
                h = urlparse(candidate).hostname
                if h:
                    allowed_hosts.add(h.lower())
        return host in allowed_hosts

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

    @router.post("/sources/sync-global")
    async def sync_global() -> Dict[str, Any]:
        """Discover open public government CCTV feeds worldwide (SG, UK, FI, USA)."""
        return await sync_global_sources(state.registry, timeout_sec=12.0)

    @router.post("/sources/sync-all")
    async def sync_all() -> Dict[str, Any]:
        """Sync both Sumatera Barat HLS portals and global open-data CCTV APIs."""
        sumbar_res, global_res = await asyncio.gather(
            sync_sumbar_sources(state.registry, timeout_sec=12.0, persist=False),
            sync_global_sources(state.registry, timeout_sec=12.0),
        )
        return {
            "sumbar": sumbar_res,
            "global": global_res,
            "total_discovered": sumbar_res["total_discovered"] + global_res["total_discovered"],
            "summary": state.registry.summary(),
        }

    @router.post("/sources/sync-sumbar")
    async def sync_sumbar(persist: bool = Query(default=False)) -> Dict[str, Any]:
        """Discover all currently open public Sumatera Barat CCTV streams concurrently."""
        return await sync_sumbar_sources(state.registry, timeout_sec=12.0, persist=persist)

    @router.get("/stream/hls-proxy")
    async def hls_proxy(url: str = Query(..., min_length=8)) -> Response:
        """CORS-safe HLS playlist/segment proxy restricted to registered public CCTV hosts."""
        if not state.is_allowed_hls_host(url):
            raise HTTPException(
                status_code=403,
                detail="Proxy target host is not in the registered public CCTV allowlist.",
            )

        client = state.get_proxy_client()
        try:
            upstream = await client.get(url)
        except httpx.TimeoutException:
            raise HTTPException(status_code=504, detail="Upstream CCTV stream timed out.")
        except Exception as exc:
            raise HTTPException(status_code=502, detail=f"Upstream error: {exc}")

        if upstream.status_code >= 400:
            raise HTTPException(
                status_code=upstream.status_code,
                detail=f"Upstream CCTV returned HTTP {upstream.status_code}.",
            )

        content_type = upstream.headers.get("content-type", "")
        is_m3u8 = (
            ".m3u8" in url.lower()
            or "mpegurl" in content_type.lower()
            or upstream.text.lstrip().startswith("#EXTM3U")
        )

        if is_m3u8:
            base_url = str(upstream.url)
            rewritten_lines: List[str] = []
            for raw_line in upstream.text.splitlines():
                line = raw_line.strip()
                if not line:
                    rewritten_lines.append("")
                elif line.startswith("#"):
                    # Rewrite URI="..." attributes inside tags like #EXT-X-MAP or #EXT-X-KEY
                    if 'URI="' in line:
                        import re as _re

                        def _rep(match: Any) -> str:
                            abs_u = urljoin(base_url, match.group(1))
                            return f'URI="/api/stream/hls-proxy?url={quote(abs_u, safe="")}"'

                        line = _re.sub(r'URI="([^"]+)"', _rep, line)
                    rewritten_lines.append(line)
                else:
                    abs_url = urljoin(base_url, line)
                    rewritten_lines.append(
                        f"/api/stream/hls-proxy?url={quote(abs_url, safe='')}"
                    )
            return Response(
                content="\n".join(rewritten_lines),
                media_type="application/vnd.apple.mpegurl",
                headers={
                    "Cache-Control": "no-store, no-cache, must-revalidate, max-age=0",
                    "Access-Control-Allow-Origin": "*",
                },
            )

        return Response(
            content=upstream.content,
            media_type=content_type or "video/mp2t",
            headers={
                "Cache-Control": "no-cache, max-age=2",
                "Access-Control-Allow-Origin": "*",
            },
        )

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
        state.tracker.reset()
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
                    if out.detection_enabled and not out.was_inference_skipped:
                        state.tracker.update(out.detection_result.detections)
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
            tracker_stats=state.tracker.get_stats(),
            supported_classes=state.model_manager.get_supported_target_classes(),
            detection_config=state.detection_config,
            registry_summary=state.registry.summary(),
            logs=logs,
        )

    @router.get("/ollama/status")
    async def ollama_status() -> Dict[str, Any]:
        """Check live Qwen3-VL-8B-Instruct availability (remote VLM or local Ollama)."""
        return await state.vlm_engine.get_status()

    @router.get("/vlm/status")
    async def vlm_status() -> Dict[str, Any]:
        """Detailed status & capabilities for Qwen3-VL-8B-Instruct engine."""
        return await state.vlm_engine.get_status()

    @router.post("/ai/memory/clear")
    async def clear_ai_memory(session_id: str = Query(default="default")) -> Dict[str, Any]:
        """Clear multi-turn conversation memory for the given session."""
        state.vlm_engine.memory.clear(session_id)
        return {"cleared": True, "session_id": session_id}

    @router.get("/history")
    async def get_history(
        source_id: Optional[str] = Query(default=None),
        city: Optional[str] = Query(default=None),
        limit: int = Query(default=25, ge=1, le=200),
    ) -> Dict[str, Any]:
        """Return SQLite time-series traffic observations & hourly trend."""
        return {
            "observations": state.history_store.get_recent(
                source_id=source_id, city=city, limit=limit
            ),
            "hourly_trend": state.history_store.get_hourly_trend(
                source_id=source_id, city=city
            ),
        }

    @router.get("/history/predict")
    async def predict_traffic(
        city: Optional[str] = Query(default=None),
        source_id: Optional[str] = Query(default=None),
    ) -> Dict[str, Any]:
        """Predict short-term (15–60 min) congestion using history + BMKG weather."""
        weather = await fetch_bmkg_weather(city or "Kota Padang")
        mod = float((weather.get("traffic_impact") or {}).get("score_modifier", 0.0)) if weather.get("available") else 0.0
        pred = state.history_store.predict_short_term(
            city=city, source_id=source_id, weather_modifier=mod
        )
        return {"prediction": pred, "weather": weather}

    # --- Watchlist (Kamera Pengawasan) Endpoints ---

    @router.get("/watchlist")
    async def list_watchlist() -> Dict[str, Any]:
        """List all cameras collected by the operator in Kamera Pengawasan."""
        items = state.history_store.list_watchlist()
        return {"count": len(items), "items": items}

    @router.post("/watchlist")
    async def add_watchlist(req: WatchlistAddRequest) -> Dict[str, Any]:
        """Add or update a global/local camera in Kamera Pengawasan."""
        item = state.history_store.add_watchlist(
            source_id=req.source_id,
            name=req.name,
            city=req.city,
            country=req.country,
            portal_url=req.portal_url,
            resolution_type=req.resolution_type,
            resolved_stream_url=req.resolved_stream_url,
        )
        return {"added": True, "item": item}

    @router.delete("/watchlist/{source_id}")
    async def remove_watchlist(source_id: str) -> Dict[str, Any]:
        """Remove a camera from Kamera Pengawasan."""
        removed = state.history_store.remove_watchlist(source_id)
        return {"removed": removed, "source_id": source_id}

    # --- Vault (Internal Data Storage & Export) Endpoints ---

    @router.get("/vault")
    async def list_vault(
        category: Optional[str] = Query(default=None),
        search: Optional[str] = Query(default=None),
        limit: int = Query(default=100, ge=1, le=500),
    ) -> Dict[str, Any]:
        items = state.history_store.list_vault(category=category, search=search, limit=limit)
        summary = state.history_store.get_vault_summary()
        return {"summary": summary, "items": items}

    @router.post("/vault", status_code=201)
    async def save_to_vault(req: VaultCreateRequest) -> Dict[str, Any]:
        rec_id = state.history_store.add_vault_record(
            title=req.title,
            category=req.category,
            source_id=req.source_id,
            source_name=req.source_name,
            city=req.city,
            country=req.country,
            status=req.status,
            density_score=req.density_score,
            vehicle_count=req.vehicle_count,
            person_count=req.person_count,
            weather_desc=req.weather_desc,
            model_used=req.model_used,
            summary=req.summary,
            payload_json=json.dumps(req.payload, ensure_ascii=False),
        )
        return {"saved": True, "id": rec_id, "summary": state.history_store.get_vault_summary()}

    @router.delete("/vault/{record_id}")
    async def delete_vault_item(record_id: int) -> Dict[str, Any]:
        deleted = state.history_store.delete_vault_record(record_id)
        return {"deleted": deleted, "id": record_id}

    @router.get("/vault/export")
    async def export_vault(fmt: str = Query(default="json")) -> Response:
        """Download all stored Vault records & observations as JSON or CSV."""
        records = state.history_store.list_vault(limit=500)
        summary = state.history_store.get_vault_summary()
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")

        if fmt.lower() == "csv":
            buf = io.StringIO()
            fieldnames = [
                "id", "created_at_utc", "title", "category", "source_id", "source_name",
                "city", "country", "status", "density_score", "vehicle_count",
                "person_count", "weather_desc", "model_used", "summary",
            ]
            writer = csv.DictWriter(buf, fieldnames=fieldnames)
            writer.writeheader()
            for r in records:
                writer.writerow({k: r.get(k, "") for k in fieldnames})
            return Response(
                content=buf.getvalue(),
                media_type="text/csv; charset=utf-8",
                headers={"Content-Disposition": f'attachment; filename="cctv_vision_vault_{stamp}.csv"'},
            )

        payload = {
            "exported_at_utc": datetime.now().isoformat(timespec="seconds"),
            "summary": summary,
            "vault_records": records,
            "recent_observations": state.history_store.get_recent(limit=200),
            "watchlist": state.history_store.list_watchlist(),
        }
        return Response(
            content=json.dumps(payload, indent=2, ensure_ascii=False),
            media_type="application/json; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="cctv_vision_vault_{stamp}.json"'},
        )

    @router.get("/weather")
    async def get_weather(city: Optional[str] = Query(default=None)) -> Dict[str, Any]:
        """Fetch live BMKG weather forecast for one Sumbar city or all 4 supported cities."""
        if city:
            data = await fetch_bmkg_weather(city)
            return {"mode": "single", "weather": data}
        items = await fetch_all_sumbar_weather()
        return {"mode": "all", "cities": items}

    @router.get("/ai/explain")
    async def ai_explain(city: Optional[str] = Query(default=None)) -> Dict[str, Any]:
        """Return live Explainable AI traffic congestion analysis + BMKG weather context."""
        last_out = state.last_output
        counts = (
            last_out.count_summary.counts_by_class if last_out else {}
        )
        total_det = (
            last_out.count_summary.total_detections_in_frame if last_out else 0
        )
        src_city = city
        if not src_city and state.active_source_id:
            src_obj = state.registry.get(state.active_source_id)
            if src_obj:
                src_city = src_obj.city
        weather = await fetch_bmkg_weather(src_city or "Kota Padang")
        xai = analyze_traffic_state(
            counts_by_class=counts,
            total_detections=total_det,
            is_streaming=state.is_streaming,
            source_name=state.active_source_name,
            weather=weather,
        )
        return {"xai": xai, "weather": weather}

    @router.post("/ai/chat")
    async def ai_chat(req: AIChatRequest) -> Dict[str, Any]:
        """Explainable AI Q&A with automatic background camera lookup, YOLO snapshot & BMKG."""
        # Auto-sync Sumbar cameras if the registry only has initial seed entries
        if len(state.registry.query(province="Sumatera Barat")) < 20:
            try:
                await sync_sumbar_sources(state.registry, timeout_sec=10.0, persist=False)
            except Exception as exc:
                logger.warning("Auto-sync Sumbar in ai_chat failed: %s", exc)

        async def _probe_source(src: Any) -> Dict[str, Any]:
            stream_url = getattr(src, "resolved_stream_url", None)
            if not stream_url:
                res = await state.resolver.resolve(
                    portal_url=src.portal_url,
                    adapter_name=src.adapter,
                    extra_params=src.extra_params,
                    source_id=src.id,
                )
                stream_url = res.resolved_url
                if stream_url:
                    state.registry.update_runtime_status(
                        src.id,
                        status=SourceStatusEnum.CONNECTED,
                        resolution_type=res.resolution_type,
                        resolved_stream_url=stream_url,
                        last_checked_utc=res.checked_at_utc,
                    )
            if not stream_url:
                return {"ok": False, "error": "URL stream kamera tidak ditemukan."}

            def _capture_and_detect() -> Dict[str, Any]:
                cap = cv2.VideoCapture(stream_url)
                if not cap.isOpened():
                    cap.release()
                    return {"ok": False, "error": "Gagal membuka stream HLS dengan OpenCV."}
                try:
                    raw_frames = []
                    # Capture a lightweight burst for temporal multi-frame understanding
                    for _ in range(9):
                        ok_read, f = cap.read()
                        if ok_read and f is not None and f.size > 0:
                            raw_frames.append(f)
                    if not raw_frames:
                        return {"ok": False, "error": "Frame kosong dari stream kamera."}

                    sampled = sample_temporal_frames(raw_frames, max_frames=3)
                    frame = sampled[-1]
                    cfg = state.detection_config
                    temp_tracker = LightweightTracker(iou_threshold=0.2, max_missed=4)
                    last_det = None
                    last_counts = None
                    temporal_b64 = []
                    for idx, sf in enumerate(sampled):
                        b64_compact = encode_compact_frame(sf, max_width=512, jpeg_quality=68)
                        if b64_compact:
                            temporal_b64.append(b64_compact)
                        det_s = state.detector.detect(
                            frame=sf,
                            confidence=float(cfg.get("confidence_threshold", 0.50)),
                            iou=float(cfg.get("iou_threshold", 0.45)),
                            imgsz=int(cfg.get("input_resolution", 480)),
                        )
                        temp_tracker.update(det_s.detections, timestamp=1.0 + idx * 0.4)
                        last_det = det_s
                        last_counts = state.counter.count(det_s.detections)

                    det = last_det
                    counts = last_counts
                    annotated = state.detector.draw_detections(frame, det.detections)

                    # Downscale snapshot slightly for crisp, lightweight chat preview
                    h, w = annotated.shape[:2]
                    heatmap = generate_density_heatmap(frame, det.detections, alpha=0.45)
                    if w > 720:
                        scale = 720.0 / w
                        new_size = (720, max(1, int(h * scale)))
                        annotated = cv2.resize(annotated, new_size)
                        heatmap = cv2.resize(heatmap, new_size)
                    ok_enc, buf = cv2.imencode(
                        ".jpg", annotated, [int(cv2.IMWRITE_JPEG_QUALITY), 78]
                    )
                    b64 = (
                        "data:image/jpeg;base64," + base64.b64encode(buf.tobytes()).decode("ascii")
                        if ok_enc
                        else None
                    )
                    ok_hm, hm_buf = cv2.imencode(
                        ".jpg", heatmap, [int(cv2.IMWRITE_JPEG_QUALITY), 76]
                    )
                    hm_b64 = (
                        "data:image/jpeg;base64," + base64.b64encode(hm_buf.tobytes()).decode("ascii")
                        if ok_hm
                        else None
                    )
                    return {
                        "ok": True,
                        "counts_by_class": counts.counts_by_class,
                        "total_detections": counts.total_detections_in_frame,
                        "snapshot_b64": b64,
                        "heatmap_b64": hm_b64,
                        "temporal_frames_b64": temporal_b64,
                        "tracker_summary": temp_tracker.get_stats(),
                    }
                finally:
                    cap.release()

            try:
                return await asyncio.wait_for(
                    asyncio.to_thread(_capture_and_detect), timeout=18.0
                )
            except asyncio.TimeoutError:
                return {"ok": False, "error": "Timeout saat mengambil snapshot kamera."}
            except Exception as exc:
                return {"ok": False, "error": str(exc)}

        last_out = state.last_output
        counts = (
            last_out.count_summary.counts_by_class if last_out else {}
        )
        total_det = (
            last_out.count_summary.total_detections_in_frame if last_out else 0
        )
        perf = last_out.performance.to_dict() if last_out else None
        src_city = req.city
        if not src_city and state.active_source_id:
            src_obj = state.registry.get(state.active_source_id)
            if src_obj:
                src_city = src_obj.city
        resp = await answer_user_question(
            req.question,
            is_streaming=state.is_streaming,
            source_name=state.active_source_name,
            source_city=src_city,
            counts_by_class=counts,
            total_detections=total_det,
            performance=perf,
            detection_config=state.detection_config,
            registry_summary=state.registry.summary(),
            all_sources=state.registry.list_all(),
            probe_source_fn=_probe_source,
            vlm_engine=state.vlm_engine,
            ollama_client=state.ollama_client,
            session_id=req.session_id,
        )

        # Persist real snapshot observations into SQLite time-series store
        probed = resp.get("probed_source")
        xai = resp.get("xai") or {}
        weather = resp.get("weather") or {}
        if probed and xai.get("analysis_mode") == "snapshot":
            try:
                state.history_store.record(
                    source_id=probed["id"],
                    source_name=probed["name"],
                    city=probed["city"],
                    vehicle_count=int(xai.get("vehicle_count", 0)),
                    person_count=int(xai.get("person_count", 0)),
                    total_detections=int(xai.get("total_detections", 0)),
                    density_score=float(xai.get("density_score", 0.0)),
                    status=str(xai.get("status", "Lancar")),
                    weather_desc=str(weather.get("weather_desc", "")),
                    temp_c=weather.get("temp_c"),
                    analysis_mode="snapshot",
                )
                # Also archive a concise record in the operator's Vault automatically
                state.history_store.add_vault_record(
                    title=f"Analisis {probed['name']}",
                    category="analysis",
                    source_id=probed["id"],
                    source_name=probed["name"],
                    city=probed["city"],
                    country=probed.get("country", "Indonesia"),
                    status=str(xai.get("status", "Lancar")),
                    density_score=float(xai.get("density_score", 0.0)),
                    vehicle_count=int(xai.get("vehicle_count", 0)),
                    person_count=int(xai.get("person_count", 0)),
                    weather_desc=str(weather.get("weather_desc", "")),
                    model_used=str(resp.get("llm_used", "yolo11n.pt")),
                    summary=str(xai.get("summary", "")),
                    payload_json=json.dumps(
                        {"xai": xai, "tracker": resp.get("tracker_summary")},
                        ensure_ascii=False,
                    ),
                )
                mod = float((weather.get("traffic_impact") or {}).get("score_modifier", 0.0)) if weather.get("available") else 0.0
                resp["prediction"] = state.history_store.predict_short_term(
                    source_id=probed["id"], weather_modifier=mod
                )
            except Exception as exc:
                logger.warning("Failed recording observation/vault to SQLite: %s", exc)

        return resp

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
