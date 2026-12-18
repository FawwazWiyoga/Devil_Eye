"""Reusable UI components for the CCTV Vision Streamlit dashboard."""

from __future__ import annotations

import html
from typing import Dict, List, Optional

import streamlit as st

from core.performance_monitor import PerformanceSnapshot
from core.stream_manager import StreamDiagnostics
from dashboard.styles import status_badge_class
from detection.vehicle_counter import FrameCountSummary
from utils.logger import LogEntry


def render_header(status_value: str) -> None:
    badge_cls = status_badge_class(status_value)
    st.markdown(
        f"""
        <div class="cctv-header">
            <div>
                <p class="cctv-title">CCTV Vision</p>
                <p class="cctv-subtitle">Real-Time Computer Vision Research Platform</p>
            </div>
            <span class="status-badge {badge_cls}">{html.escape(status_value)}</span>
        </div>
        """,
        unsafe_allow_html=True,
    )


def render_performance_metrics(
    snap: Optional[PerformanceSnapshot], diag: StreamDiagnostics
) -> None:
    st.subheader("Performance Metrics")
    c1, c2, c3, c4 = st.columns(4)
    if snap is not None:
        c1.metric("Processing FPS", f"{snap.processing_fps:.1f}")
        c2.metric("Average FPS", f"{snap.average_processing_fps:.1f}")
        c3.metric("Source Video FPS", f"{snap.source_video_fps:.1f}")
        c4.metric("Model Inference FPS", f"{snap.model_inference_fps:.1f}")

        c5, c6, c7, c8 = st.columns(4)
        c5.metric("Inference Latency", f"{snap.inference_latency_ms:.1f} ms")
        c6.metric("Frame Retrieval Latency", f"{snap.frame_retrieval_latency_ms:.1f} ms")
        c7.metric("Frame Resolution", f"{snap.frame_width}x{snap.frame_height}")
        c8.metric("Connection Uptime", f"{snap.stream_uptime_sec:.1f} s")

        c9, c10, c11, _ = st.columns(4)
        c9.metric("Total Latency", f"{snap.total_processing_latency_ms:.1f} ms")
        c10.metric("CPU Utilization", f"{snap.cpu_percent:.1f} %")
        c11.metric("Process RAM", f"{snap.ram_used_mb:.1f} MB")
    else:
        c1.metric("Processing FPS", "0.0")
        c2.metric("Average FPS", "0.0")
        c3.metric("Source Video FPS", f"{diag.approximate_fps:.1f}")
        c4.metric("Model Inference FPS", "0.0")

        c5, c6, c7, c8 = st.columns(4)
        c5.metric("Inference Latency", "0.0 ms")
        c6.metric("Frame Retrieval Latency", f"{diag.frame_retrieval_latency_ms:.1f} ms")
        c7.metric("Frame Resolution", f"{diag.frame_width}x{diag.frame_height}")
        c8.metric("Connection Uptime", f"{diag.total_connection_duration_sec:.1f} s")


def render_detection_results(
    counts: Optional[FrameCountSummary],
    supported_classes: List[str],
    detection_enabled: bool,
) -> None:
    st.subheader("Detection Results (Current Frame)")
    if not detection_enabled:
        st.info("Object detection is currently disabled.")
        return

    c_map: Dict[str, int] = counts.counts_by_class if counts else {}
    total_det = counts.total_detections_in_frame if counts else 0

    st.metric("Total Detections in Current Frame", total_det)
    row1 = st.columns(3)
    row1[0].metric("Cars", c_map.get("car", 0))
    row1[1].metric("Motorcycles", c_map.get("motorcycle", 0))
    row1[2].metric("Buses", c_map.get("bus", 0))

    row2 = st.columns(3)
    row2[0].metric("Trucks", c_map.get("truck", 0))
    row2[1].metric("Bicycles", c_map.get("bicycle", 0))
    row2[2].metric("Persons", c_map.get("person", 0))

    st.markdown(
        "<p class='metric-note'>Note: Counts reflect per-frame detections only, "
        "not unique vehicles passing through an intersection (requires tracking).</p>",
        unsafe_allow_html=True,
    )
    if supported_classes:
        st.caption(f"Model-supported target classes: {', '.join(supported_classes)}")


def render_system_logs(logs: List[LogEntry]) -> None:
    st.subheader("System Logs")
    if not logs:
        st.caption("No system events recorded yet.")
        return
    lines = []
    for entry in reversed(logs[-30:]):
        safe_msg = html.escape(entry.message)
        lines.append(
            f"[{entry.timestamp}] <b>{entry.level}</b> ({html.escape(entry.logger_name)}): {safe_msg}"
        )
    st.markdown(f"<div class='log-box'>{'<br>'.join(lines)}</div>", unsafe_allow_html=True)
