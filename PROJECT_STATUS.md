# PROJECT STATUS — CCTV Vision (v3.2)

**Last Updated**: 2026-12-26
**Current Development Phase**: v3.2 — Lightweight Offloaded `Qwen3-VL-8B-Instruct` Engine, Multi-Frame Temporal VQA & Session Memory

---

## 1. Completed Features

- **Qwen3-VL-8B-Instruct Offloaded Engine (`backend/app/core/vlm_engine.py`)**:
  - Zero heavy 8B PyTorch weights loaded in FastAPI RAM (keeps backend lightweight & fast).
  - Supports **Local Ollama** (`OLLAMA_MODEL=qwen3-vl:8b`) or any **OpenAI-compatible GPU server** (`VLM_API_BASE` + `VLM_API_KEY`, e.g., vLLM / LM Studio / SGLang serving `Qwen/Qwen3-VL-8B-Instruct`).
  - Covers `object_understanding`, `activity_understanding`, `temporal_understanding` (3 evenly spaced keyframes), `visual_question_answering`, `context_retention` (bounded 8-turn sliding-window `SessionMemory`), and `real_time_practicality`.
  - Lightweight optimizations: frame downscale (`max_width=512`, JPEG q=68), short-TTL query cache (`15s`), YOLO + `LightweightTracker` fusion, and honest grounded fallback when VLM server is offline.
  - Endpoints: `GET /api/vlm/status`, `POST /api/ai/memory/clear`, updated `POST /api/ai/chat`.
- **Test Results (2026-12-26)**: `pytest backend/tests -v` → **24 passed in 4.35s**.

## 2. Previous Milestones
- **Global Open Public CCTV Sync (`backend/app/core/global_sync.py`)**:
  - Aggregates open, unauthenticated official government APIs (zero API keys, zero CAPTCHA/anti-bot bypass):
    - **Sumatera Barat, Indonesia** (4 official portals): **103 live HLS cameras** (Padang, Bukittinggi, Solok, Pesisir Selatan)
    - **Singapore** (`api.data.gov.sg/v1/transport/traffic-images`): **8 live snapshot cameras**
    - **London, UK** (`api.tfl.gov.uk/Place/Type/JamCam`): **80 sampled live MP4/JPEG cameras** (889 available upstream)
    - **Finland** (`tie.digitraffic.fi/api/weathercam/v1/stations`, CC BY 4.0): **80 sampled road/weather cameras** (811 available upstream)
    - **Austin, Texas, USA** (`data.austintexas.gov/resource/b4k4-adkb.json`): **80 sampled roadway cameras** (1,000 rows available upstream)
  - New endpoints: `POST /api/sources/sync-global` and `POST /api/sources/sync-all`.
  - Updated `backend/app/models.py` coordinate validation to worldwide bounds (`latitude: -90..90`, `longitude: -180..180`) and added `country`, `SNAPSHOT`, and `MP4` types.
- **Animated World Map Primary View (`frontend/js/map.js`, `frontend/index.html`)**:
  - Default landing view is now **Peta Dunia** with CartoDB Dark Matter cartographic basemap (clean, muted, zero harsh inversion).
  - Smooth `flyTo` motion navigation pills (`Dunia`, `Sumbar`, `Indonesia`, `Singapore`, `London`, `Finland`, `Austin USA`).
  - Animated slide-in camera preview drawer playing HLS (`hls.js`), MP4 video loops (TfL), or auto-refreshing snapshots (SG, FI, USA) with one-click **Inspeksi AI (YOLO)**.
- **Collapsible Left Sidebar with Smooth Motion (`frontend/css/layout.css`, `frontend/js/app.js`)**:
  - Smooth `cubic-bezier(0.22, 1, 0.36, 1)` collapse (`232px` ↔ `64px` icon rail) expanding the main workspace and automatically resizing the Leaflet map.
- **Bottom Footer Navbar**:
  - Clean footer containing **About**, **Privacy**, **Terms**, and **Legal** modals with honest privacy policy and source attribution.

---

## 2. Verification Results (2026-12-26)

- `.\.venv\Scripts\python.exe -m pytest backend/tests -v`: **19 passed in 5.39s**
- `POST /api/sources/sync-global`: **HTTP 200 — 248 live global cameras discovered**
  - Singapore (LTA): `ok (8 cameras)`
  - London, UK (TfL): `ok (80 sampled)`
  - Finland (Digitraffic): `ok (80 sampled)`
  - Austin, USA (Open Data): `ok (80 sampled)`
- Total combined with Sumatera Barat (`sync-all`): **~351 live cameras across 5 countries & 3 continents**.

---

## 3. How to Run

```powershell
.\.venv\Scripts\python.exe -m uvicorn backend.app.main:app --reload --host 0.0.0.0 --port 8000
```
Open `http://localhost:8000`.
