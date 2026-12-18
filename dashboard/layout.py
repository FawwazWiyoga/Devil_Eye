"""Main Streamlit layout and session orchestration for CCTV Vision."""

from __future__ import annotations

from datetime import datetime
from typing import Optional

import cv2
import streamlit as st

from config.settings import AppSettings, ExperimentConfig
from config.sources import (
    INITIAL_RESEARCH_TARGET,
    PUBLIC_CCTV_PRESETS,
    SourceType,
    VideoSourceConfig,
)
from core.frame_processor import FrameProcessor, ProcessedFrameOutput
from core.performance_monitor import PerformanceMonitor
from core.stream_manager import ConnectionStatus, StreamManager
from core.video_reader import VideoReader
from dashboard.components import (
    render_detection_results,
    render_header,
    render_performance_metrics,
    render_system_logs,
)
from dashboard.styles import inject_styles
from detection.detector import UltralyticsDetector
from detection.model_manager import ModelManager
from detection.vehicle_counter import VehicleCounter
from utils.logger import get_logger, get_recent_logs, setup_logging
from utils.validators import classify_stream_protocol

logger = get_logger("dashboard")


def _init_session_state(settings: AppSettings) -> None:
    if "initialized" in st.session_state:
        return
    setup_logging(log_dir=settings.logs_dir, level=settings.log_level)

    stream_manager = StreamManager(
        connect_timeout_sec=settings.connect_timeout_sec,
        read_timeout_sec=settings.read_timeout_sec,
        max_reconnect_attempts=settings.max_reconnect_attempts,
        reconnect_backoff_sec=settings.reconnect_backoff_sec,
    )
    video_reader = VideoReader(stream_manager=stream_manager, auto_reconnect=True)
    model_manager = ModelManager(models_dir=settings.models_dir)
    detector = UltralyticsDetector(
        model_manager=model_manager,
        weights=settings.model_name,
        device=settings.device,
    )
    counter = VehicleCounter()
    perf_monitor = PerformanceMonitor()
    processor = FrameProcessor(
        stream_manager=stream_manager,
        video_reader=video_reader,
        detector=detector,
        counter=counter,
        performance_monitor=perf_monitor,
    )

    st.session_state.settings = settings
    st.session_state.stream_manager = stream_manager
    st.session_state.video_reader = video_reader
    st.session_state.model_manager = model_manager
    st.session_state.detector = detector
    st.session_state.perf_monitor = perf_monitor
    st.session_state.processor = processor
    st.session_state.is_streaming = False
    st.session_state.last_output = None
    st.session_state.initialized = True


def _build_source_config(
    source_choice: str,
    preset_name: str,
    video_path: str,
    stream_url: str,
) -> VideoSourceConfig:
    if source_choice == "Public CCTV (Kota Solok)":
        for preset in PUBLIC_CCTV_PRESETS:
            if preset["name"] == preset_name:
                return VideoSourceConfig(
                    source_type=SourceType.STREAM_URL,
                    value=preset["url"],
                    label=preset["name"],
                )
    if source_choice == "Local Video File":
        return VideoSourceConfig(
            source_type=SourceType.VIDEO_FILE,
            value=video_path.strip(),
            label=video_path.strip() or "local_video",
        )
    return VideoSourceConfig(
        source_type=SourceType.STREAM_URL,
        value=stream_url.strip(),
        label=stream_url.strip(),
    )


def render_dashboard() -> None:
    st.set_page_config(
        page_title="CCTV Vision — Research Platform",
        layout="wide",
        initial_sidebar_state="expanded",
    )
    inject_styles()

    settings = AppSettings()
    _init_session_state(settings)

    stream_manager: StreamManager = st.session_state.stream_manager
    video_reader: VideoReader = st.session_state.video_reader
    model_manager: ModelManager = st.session_state.model_manager
    detector: UltralyticsDetector = st.session_state.detector
    perf_monitor: PerformanceMonitor = st.session_state.perf_monitor
    processor: FrameProcessor = st.session_state.processor

    # --- Sidebar: Source & Detection Configuration ---
    with st.sidebar:
        st.header("CCTV Source")
        source_choice = st.selectbox(
            "Source Type",
            options=[
                "Public CCTV (Kota Solok)",
                "Authorized Direct Stream URL",
                "Local Video File",
            ],
            index=0,
        )

        preset_names = [p["name"] for p in PUBLIC_CCTV_PRESETS]
        preset_name = preset_names[0]
        video_path = settings.local_video_path
        stream_url = settings.authorized_stream_url

        if source_choice == "Public CCTV (Kota Solok)":
            preset_name = st.selectbox("Select CCTV Camera", options=preset_names, index=0)
        elif source_choice == "Local Video File":
            video_path = st.text_input(
                "Local Video File Path",
                value=video_path,
                placeholder="e.g., samples/traffic.mp4",
            )
        else:
            stream_url = st.text_input(
                "Authorized Direct Stream URL",
                value=stream_url,
                placeholder="rtsp://... or https://.../stream.m3u8",
            )
            if stream_url and classify_stream_protocol(stream_url) == "http_or_webpage":
                st.info(
                    "Experimental trial: URL is an HTML webpage. On Start, CCTV Vision will "
                    "attempt to extract a public embedded .m3u8 / video stream URL from the page HTML."
                )

        with st.expander("Official CCTV Source Info"):
            st.caption(f"Location: {INITIAL_RESEARCH_TARGET['location']}")
            st.caption(f"Provider: {INITIAL_RESEARCH_TARGET['provider']}")
            st.caption(f"Portal: {INITIAL_RESEARCH_TARGET['official_portal']}")
            st.caption(f"Status: {INITIAL_RESEARCH_TARGET['direct_stream_status']}")

        st.divider()
        st.header("Detection Configuration")
        detection_enabled = st.checkbox("Enable Object Detection", value=True)
        model_weights = st.selectbox(
            "Model Weights",
            options=["yolo11n.pt", "yolov8n.pt", "rtdetr-l.pt"],
            index=0,
        )
        architecture = "rtdetr" if model_weights.startswith("rtdetr") else "yolo"
        device_choice = st.selectbox("Device", options=["auto", "cpu", "cuda:0"], index=0)
        confidence_threshold = st.slider(
            "Confidence Threshold",
            min_value=0.10,
            max_value=0.95,
            value=float(settings.confidence_threshold),
            step=0.05,
        )
        iou_threshold = st.slider(
            "IoU Threshold",
            min_value=0.10,
            max_value=0.95,
            value=float(settings.iou_threshold),
            step=0.05,
        )
        input_resolution = st.selectbox(
            "Input Resolution", options=[320, 480, 640, 960], index=2
        )
        frame_interval = st.slider(
            "Frame Processing Interval",
            min_value=1,
            max_value=10,
            value=int(settings.frame_interval),
            step=1,
        )

        st.divider()
        st.header("Research & Privacy")
        experiment_name = st.text_input("Experiment Name", value="baseline_vehicle_detection")
        st.caption("Privacy: Raw CCTV footage recording is disabled by default.")

        col_exp1, col_exp2 = st.columns(2)
        if col_exp1.button("Export CSV", width="stretch"):
            stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            out_csv = settings.experiments_dir / f"{experiment_name}_{stamp}.csv"
            saved = perf_monitor.export_csv(out_csv)
            if saved:
                st.success(f"Saved: {saved.name}")
            else:
                st.warning("No metrics recorded yet.")

        if col_exp2.button("Save Exp Log", width="stretch"):
            exp_cfg = ExperimentConfig(
                experiment_name=experiment_name,
                source_type=source_choice,
                source_label=stream_manager.diagnostics.source_label,
                model_architecture=architecture,
                model_weights=model_weights,
                confidence_threshold=confidence_threshold,
                iou_threshold=iou_threshold,
                input_resolution=int(input_resolution),
                frame_processing_interval=int(frame_interval),
                device=device_choice,
            )
            stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            saved_json = perf_monitor.export_experiment_log(
                output_dir=settings.experiments_dir,
                experiment_id=f"{experiment_name}_{stamp}",
                model_name=model_weights,
                configuration=exp_cfg.to_dict(),
                source_type=source_choice,
            )
            if saved_json:
                st.success(f"Saved: {saved_json.name}")
            else:
                st.warning("No metrics recorded yet.")

    # Update detector parameters dynamically
    detector.weights = model_weights
    detector.device = device_choice
    detector.architecture = architecture

    # --- Header ---
    render_header(stream_manager.status.value)

    # --- Controls: Start / Stop / Reconnect ---
    ctrl1, ctrl2, ctrl3, ctrl4 = st.columns([1, 1, 1, 3])
    if ctrl1.button("Start", type="primary", width="stretch"):
        src_cfg = _build_source_config(source_choice, preset_name, video_path, stream_url)
        video_reader.stop()
        perf_monitor.reset()
        processor.reset()
        st.session_state.last_output = None

        if detection_enabled and (
            not model_manager.is_loaded or model_manager.loaded_weights != model_weights
        ):
            with st.spinner(f"Loading model '{model_weights}' (first run may download weights)..."):
                detector.ensure_loaded()

        if stream_manager.connect(src_cfg):
            video_reader.start()
            st.session_state.is_streaming = True
        else:
            st.session_state.is_streaming = False

    if ctrl2.button("Stop", width="stretch"):
        st.session_state.is_streaming = False
        video_reader.stop()
        stream_manager.release()

    if ctrl3.button("Reconnect", width="stretch"):
        video_reader.stop()
        if stream_manager.reconnect():
            video_reader.start()
            st.session_state.is_streaming = True
        else:
            st.session_state.is_streaming = False

    diag = stream_manager.diagnostics
    ctrl4.caption(
        f"Source: `{diag.source_type}` | Label: `{diag.source_label or 'None'}` | "
        f"Reconnects: {diag.reconnection_attempts}"
    )

    if diag.last_error and stream_manager.status != ConnectionStatus.CONNECTED:
        st.error(f"{stream_manager.status.value}: {diag.last_error}")

    # --- Live Monitoring Fragment (updates in-place without full-page rerun flicker) ---
    run_interval = 0.25 if st.session_state.is_streaming else None

    @st.fragment(run_every=run_interval)
    def _live_monitoring_panel() -> None:
        latest_out: Optional[ProcessedFrameOutput] = st.session_state.last_output

        if st.session_state.is_streaming and video_reader.is_running:
            out = processor.process_latest(
                detection_enabled=detection_enabled,
                confidence_threshold=confidence_threshold,
                iou_threshold=iou_threshold,
                input_resolution=int(input_resolution),
                frame_interval=int(frame_interval),
            )
            if out is not None:
                st.session_state.last_output = out
                latest_out = out

        left_col, right_col = st.columns([2.2, 1.0])
        if latest_out is not None:
            rgb = cv2.cvtColor(latest_out.frame_bgr, cv2.COLOR_BGR2RGB)
            left_col.image(rgb, channels="RGB", width="stretch")
        elif st.session_state.is_streaming:
            left_col.info("Waiting for first video frame from source...")
        else:
            left_col.info(
                "Select a video source in the sidebar and click **Start** to begin monitoring."
            )

        with right_col:
            render_detection_results(
                counts=latest_out.count_summary if latest_out else None,
                supported_classes=model_manager.get_supported_target_classes(),
                detection_enabled=detection_enabled,
            )

        st.divider()
        render_performance_metrics(
            snap=latest_out.performance if latest_out else None,
            diag=stream_manager.diagnostics,
        )

        st.divider()
        render_system_logs(get_recent_logs(limit=40))

    _live_monitoring_panel()
