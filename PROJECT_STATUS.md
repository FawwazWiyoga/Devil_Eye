# PROJECT STATUS — CCTV Vision (v3.0)

**Last Updated**: 2026-12-23
**Current Development Phase**: v3.0 — Tracking, Visual XAI Heatmap, SQLite History/Prediction, Calibration & Local Ollama Layer

---

## 1. Completed Features

- **Multi-Object Tracking & Motion (`backend/app/detection/tracker.py`)**:
  - `LightweightTracker`: Zero-dependency pure-Python IoU + centroid tracker (works cleanly on Python 3.13 without `lap`).
  - Tracks `unique_vehicles_total`, `active_tracks`, `avg_speed_px_s`, and `motion_state` (`Diam / Tersendat`, `Melambat`, `Mengalir Lancar`), exposed live in `GET /api/status` and **Pemantauan Kondisi Model**.
- **Visual Explainable AI Heatmap (`backend/app/core/xai_heatmap.py`)**:
  - Generates a PCU-weighted Gaussian spatial density heatmap overlay (`heatmap_b64`) from live YOLO detections, toggleable inside every AI snapshot chat bubble.
- **SQLite Time-Series History & Short-Term Prediction (`backend/app/core/history_store.py`)**:
  - Persists every live AI snapshot observation to `experiments/traffic_history.db`.
  - Endpoints: `GET /api/history` (records + hourly trend) and `GET /api/history/predict` (15–60 min trend + BMKG weather modifier).
- **Per-Camera Threshold Calibration (`backend/app/core/explainable_ai.py`)**:
  - `get_thresholds_for_source()` applies distinct calibration profiles (`area_publik`, `simpang_pasar`, `default`) and always excludes placeholder `-portal` seed entries when individual cameras exist.
- **Local Ollama Integration (`backend/app/core/ollama_client.py`)**:
  - Auto-detects local Ollama at `http://127.0.0.1:11434` (`GET /api/ollama/status`).
  - Strictly grounded prompt: rewrites narrative warmly using ONLY real YOLO, BMKG, and history facts.
  - Falls back seamlessly to the local grounded narrative engine when Ollama is not installed/running (status pill shown in the AI view).

---

## 2. Test Results (2026-12-23)

- `.\.venv\Scripts\python.exe -m pytest backend/tests -v`: **19 passed in 3.17s**
  - Existing tests: 13 passed
  - New tests (`test_xai_history_tracker.py`): 6 passed (history store + prediction, tracker unique/motion, heatmap overlay, calibration & city matching, Ollama offline fallback, new API smoke tests).

---

## 3. Environment Note (Ollama)

Ollama was **not yet installed** on this machine at verification time. The dashboard works 100% out of the box using the grounded local narrative engine. To activate local LLM narratives automatically:

1. Install Ollama from https://ollama.com/download
2. Pull a lightweight Indonesian-capable model:
   ```powershell
   ollama pull qwen2.5:3b
   ```
3. Restart/refresh the dashboard — the **Ollama status pill** in the AI view will automatically turn green (`Ollama: qwen2.5:3b`).

---

## 4. How to Run

```powershell
.\.venv\Scripts\python.exe -m uvicorn backend.app.main:app --reload --host 0.0.0.0 --port 8000
```
