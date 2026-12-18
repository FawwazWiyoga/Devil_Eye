"""Minimal dark-theme styling for the CCTV Vision research dashboard."""

from __future__ import annotations

import streamlit as st

DARK_CSS = """
<style>
    .block-container {
        padding-top: 1.2rem;
        padding-bottom: 1.5rem;
        max-width: 1400px;
    }
    .cctv-header {
        display: flex;
        justify-content: space-between;
        align-items: center;
        padding: 0.75rem 1.1rem;
        background-color: #111827;
        border: 1px solid #1F2937;
        border-radius: 8px;
        margin-bottom: 1rem;
    }
    .cctv-title {
        font-size: 1.45rem;
        font-weight: 700;
        color: #F8FAFC;
        margin: 0;
    }
    .cctv-subtitle {
        font-size: 0.85rem;
        color: #94A3B8;
        margin: 0;
    }
    .status-badge {
        padding: 0.3rem 0.75rem;
        border-radius: 999px;
        font-size: 0.8rem;
        font-weight: 600;
        letter-spacing: 0.02em;
    }
    .status-connected { background: #064E3B; color: #6EE7B7; border: 1px solid #059669; }
    .status-connecting { background: #1E3A8A; color: #93C5FD; border: 1px solid #2563EB; }
    .status-warning { background: #78350F; color: #FCD34D; border: 1px solid #D97706; }
    .status-error { background: #7F1D1D; color: #FCA5A5; border: 1px solid #DC2626; }
    .status-idle { background: #1F2937; color: #CBD5E1; border: 1px solid #374151; }
    .metric-note {
        font-size: 0.78rem;
        color: #94A3B8;
        margin-top: 0.25rem;
    }
    .log-box {
        background-color: #090D16;
        border: 1px solid #1F2937;
        border-radius: 6px;
        padding: 0.65rem;
        font-family: Consolas, monospace;
        font-size: 0.78rem;
        max-height: 240px;
        overflow-y: auto;
        color: #CBD5E1;
    }
</style>
"""


def inject_styles() -> None:
    st.markdown(DARK_CSS, unsafe_allow_html=True)


def status_badge_class(status_value: str) -> str:
    if status_value == "Connected":
        return "status-connected"
    if status_value == "Connecting":
        return "status-connecting"
    if status_value in {"Stream interrupted", "Connection timeout"}:
        return "status-warning"
    if status_value in {"Stream unavailable", "Invalid source"}:
        return "status-error"
    return "status-idle"
