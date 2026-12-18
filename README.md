# CCTV Vision (v2)

**Nationwide Public CCTV Monitoring Platform (Indonesia) — Real-Time Computer Vision Research Platform**

CCTV Vision is a modular, research-oriented web platform designed as the technical foundation for an undergraduate Computer Science thesis (*Tugas Akhir*). It maintains an extensible registry of public CCTV portals across Indonesia, displays them on an interactive clustered map, resolves playable streams where technically and legally possible, and runs real-time object detection and per-frame vehicle counting on the active feed.

---

## 1. Project Overview

- **Extensible Source Registry (`backend/app/core/source_registry.py`)**: Backed by `backend/app/data/sources.json`, queryable by province, city, category (`atcs_kota`, `toll_road`, `national_aggregator`), and status.
- **Pluggable Stream Resolver (`backend/app/core/stream_resolver.py`)**: Rate-limited HTML/JS inspection with adapters (`generic`, `solok`, `lewatmana`, `bpjt`) that classify streams as `hls`, `mjpeg`, `iframe_embed`, `direct`, or `unresolved` without bypassing authentication, CAPTCHAs, or anti-bot protections.
- **Low-Latency Video Pipeline (`stream_manager.py`, `video_reader.py`, `frame_processor.py`)**: Connects to resolved streams, local video files, or local webcams; decodes/processes only the active feed.
- **Replaceable Computer Vision (`model_manager.py`, `detector.py`, `vehicle_counter.py`)**: Ultralytics YOLO/RT-DETR detection with configurable confidence, IoU, resolution, and frame interval, plus per-frame class-wise vehicle counting.
- **Responsive Map-First Web Dashboard (`frontend/`)**: FastAPI-served HTML5/CSS3/vanilla JS frontend with Leaflet.js, MarkerCluster, `hls.js`, dark theme, and mobile/tablet/desktop layouts.

---

## 2. Architecture

```text
Project/
├── backend/
│   ├── app/
│   │   ├── main.py                  # FastAPI entrypoint (mounts frontend/ + /api)
│   │   ├── config.py                # AppSettings & ExperimentConfig
│   │   ├── models.py                # Pydantic schemas
│   │   ├── api/routes.py            # REST & MJPEG endpoints
│   │   ├── core/
│   │   │   ├── source_registry.py
│   │   │   ├── stream_resolver.py
│   │   │   ├── stream_manager.py
│   │   │   ├── video_reader.py
│   │   │   ├── frame_processor.py
│   │   │   └── performance_monitor.py
│   │   ├── detection/
│   │   │   ├── model_manager.py
│   │   │   ├── detector.py
│   │   │   └── vehicle_counter.py
│   │   ├── data/sources.json        # Extensible seed registry
│   │   └── utils/
│   │       ├── logger.py
│   │       └── validators.py
│   ├── tests/                       # Pytest suite (registry, resolver, manager, detector, API)
│   └── requirements.txt
├── frontend/
│   ├── index.html
│   ├── css/ (variables.css, layout.css, components.css)
│   └── js/  (api.js, map.js, player.js, app.js)
├── logs/
├── models/
├── experiments/
├── .env.example
├── requirements.txt
├── README.md
└── PROJECT_STATUS.md
```

---

## 3. Prerequisites & Installation (Windows)

- **Python**: 3.11+ (tested on 3.13.7)
- **FFmpeg**: Installed and available in `PATH`

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

Copy `.env.example` to `.env` if you want custom defaults.

---

## 4. Running the Application

Start the FastAPI backend (which also serves the responsive frontend at `/`):

```powershell
.\.venv\Scripts\Activate.ps1
uvicorn backend.app.main:app --reload --host 0.0.0.0 --port 8000
```

Open `http://localhost:8000` in your browser (desktop, tablet, or mobile).

Run the backend test suite:

```powershell
.\.venv\Scripts\python.exe -m pytest backend/tests -v
```

---

## 5. Adding a New CCTV Source to the Registry

- **Via UI**: Click **+ Add Source** in the dashboard header and submit the form (persists directly to `backend/app/data/sources.json`).
- **Via API**: `POST /api/sources` with JSON body (`name`, `city`, `province`, `category`, `portal_url`, `latitude`, `longitude`).
- **Via Data File**: Add an entry to `backend/app/data/sources.json` without modifying Python code.

---

## 6. Configuring Manual / Local Video Sources

Click **Manual / Local Input** in the header to test without external portals:
- **Local Video File**: Path to `.mp4`, `.avi`, or `.mkv`
- **Authorized Direct Stream URL**: Direct `.m3u8`, `rtsp://`, or `.mjpg`
- **Local Webcam**: Camera index (e.g., `0`)

---

## 7. Troubleshooting

- **A source shows as `Unresolved` — what do I do?**
  `Unresolved` means the portal either returned an HTTP/SSL/DNS/timeout error or loads its video player dynamically via client-side JavaScript / interactive map selection (or uses CAPTCHA, which is never bypassed). Click **View at Original Portal** in the video panel to open the official site in a new tab, or supply a verified direct `.m3u8` URL via **Manual / Local Input**.
- **Low FPS on CPU**: Increase **Frame Interval** (e.g., `2` or `3`) or lower **Input Resolution** (`480` or `320`) in **Detection Configuration** and click **Apply Detection Config**.

---

## 8. Performance Metrics & Research Roadmap

Recorded metrics per active feed: `processing_fps`, `average_processing_fps`, `source_video_fps`, `model_inference_fps`, `inference_latency_ms`, `frame_retrieval_latency_ms`, `total_processing_latency_ms`, `cpu_percent`, `ram_used_mb`, `frame_width`, `frame_height`, `stream_uptime_sec`, and registry `resolver_success_rate_pct`. Exportable to CSV and JSON in `experiments/`.

Future thesis phases: literature review, multi-object tracking (ByteTrack/BoT-SORT) for unique vehicle counting, and comparative model benchmarking (YOLO vs. RT-DETR).
