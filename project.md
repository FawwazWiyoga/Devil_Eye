# PROJECT: CCTV VISION
## Nationwide Public CCTV Monitoring Platform (Indonesia) — Real-Time Computer Vision Research Platform

Act as a Senior Full-Stack Engineer, Computer Vision Engineer, and AI Research Engineer.

Your task is to develop a modular, extensible, research-oriented platform that aggregates **publicly accessible CCTV sources across Indonesia**, displays them on an interactive map, streams them where technically possible, and applies real-time computer vision (object detection, vehicle counting) on selected feeds.

This remains the technical foundation of an undergraduate Computer Science thesis (Tugas Akhir). Prioritize technical correctness, reproducibility, modular architecture, and measurable experimental results over visual polish — but the dashboard must still look professional and work well on any device.

> **Revision note (v2):** This replaces the single-camera feasibility brief. Scope is now a nationwide, multi-source monitoring system with a map-first, fully responsive web dashboard. Section 2 below replaces the single hardcoded CCTV target with an extensible source registry.

---

# 1. PROJECT OBJECTIVE

Develop a system capable of:

1. Maintaining a **registry of public CCTV/traffic-camera sources** from across Indonesia (multiple cities/provinces, national toll-road cameras, national aggregators).
2. Resolving each registered portal into a playable stream where technically and legally possible (HLS/M3U8, MJPEG, embeddable iframe), or clearly marking it as "unresolved / view at source" when not possible.
3. Displaying all sources on an **interactive map of Indonesia**, clustered by city/province, with status indicators (online / offline / unresolved).
4. Streaming a selected camera's live feed in the dashboard when resolvable.
5. Performing real-time object detection on a selected feed using a Computer Vision model.
6. Counting detected vehicles per frame, per class.
7. Measuring processing and network performance per source.
8. Recording experimental logs and evaluation metrics.
9. Being usable and legible on desktop, tablet, and mobile.

The first engineering milestone is **not** a complete AI surveillance platform. It is establishing: (a) a trustworthy, growable registry of real public CCTV sources, and (b) a working end-to-end path from "pick a camera on the map" to "see its live feed" for at least one source, before layering detection on top.

Build the project incrementally. Do not fabricate coverage — a partial, honest registry that is architected to grow is correct; a registry that pretends to be exhaustive is not.

---

# 2. CCTV SOURCE STRATEGY (NATIONWIDE, NO AUTHENTICATION BYPASS)

There is no single official API that lists every CCTV camera in Indonesia. Coverage is fragmented across hundreds of city/regency ATCS (Area Traffic Control System) portals, a few national aggregators, and national toll-road/transport-ministry portals. The system must therefore be built around an **extensible source registry**, not a hardcoded list that claims completeness.

"No authentication needed" means: **only integrate sources that are already open to the public without login, token, paywall, or CAPTCHA** — never bypass, forge, or circumvent access controls of any kind. If a portal requires login or anti-bot clearance, it is out of scope, full stop.

### 2.1 Seed sources (verified to exist as of this research; re-verify before relying on them)

These are **portals**, not individually-verified per-camera stream URLs. Each portal may expose many cameras internally; the exact stream endpoint of each camera must be resolved at runtime (see `stream_resolver`), never hardcoded from memory.

| Source | Scope | Portal URL | Notes |
|---|---|---|---|
| ATCS DKI Jakarta | City (Jakarta) | atcs-jakarta.com/Maps | Official Jakarta Transportation Agency ATCS |
| Jakarta Smart City | City (Jakarta) | smartcity.jakarta.go.id | Jakarta provincial government portal |
| Lewatmana.com | National aggregator | lewatmana.com/cam | Private aggregator since ~2008; Jabodetabek, Bandung, Surabaya |
| BPJT (Badan Pengatur Jalan Tol) | National, toll roads | bpjt.pu.go.id/cctv/ | Ministry of Public Works; covers toll roads across many provinces |
| Bina Marga PU | National, toll roads | binamarga.pu.go.id/contents/cctv_tol/ | Requires a `id_ruas` (toll segment) parameter per road |
| Kemenhub Mudik CCTV | National, seasonal | mudik.kemenhub.go.id/cctv | Ministry of Transportation; most active during Lebaran travel season |
| ATCS Kota Bandung ("Pelindung") | City (Bandung) | pelindung.bandung.go.id | Official Bandung Transportation Agency |
| ATCS Dishub Bandung | City (Bandung) | atcs-dishub.bandung.go.id | 200+ camera points reported |
| ATCS Kota Cirebon | City (Cirebon) | dishub.cirebonkota.go.id/atcs/ | Official Cirebon city portal |
| ATCS Kota Padang | City (Padang) | atcs.dishub.padang.go.id | Same region as the original thesis target (Kota Solok, West Sumatra) |
| CCTV Publik Kota Yogyakarta | City (Yogyakarta) | cctv.jogjakarta.go.id | ~182 public cameras reported (2025 city data) |
| CCTV Kanjeng Gresik | Regency (Gresik) | cctvkanjeng.gresikkab.go.id | Official Gresik regency portal |

Treat this table as a **seed list to bootstrap the registry**, not the final coverage. Expanding it (more cities, more provinces) is ongoing work, not a one-time task — build the registry so new portals can be added without code changes (data file or admin endpoint, not hardcoded Python).

### 2.2 Constraints (unchanged from the original brief, apply to every source)

- A portal's public viewing page is not automatically a valid video input (OpenCV/FFmpeg source). Treat it as an unknown until resolved.
- Lightweight HTML/JS inspection to discover publicly embedded HLS/M3U8/RTSP/MJPEG endpoints is permitted, **without** bypassing authentication, CAPTCHAs, or anti-bot protections, and without forging credentials.
- No aggressive polling: rate-limit requests per host; identify the bot with a descriptive User-Agent; respect `robots.txt` where applicable for crawling-style discovery.
- Do not download or persist CCTV footage unless the source's terms explicitly allow it; default to no recording.
- Never log or expose private tokens, cookies, or session identifiers (irrelevant here since no authenticated sources are in scope, but applies to any transient tokens a public HLS manifest might embed).
- If a source cannot be resolved into a playable stream, say so in the UI and link to the original portal — never fabricate a working player for a dead or unresolved source.
- The system must also keep supporting, for development/testing without depending on any external portal being up:
  1. Local webcam input.
  2. Local video file input.
  3. Any other authorized direct stream URL the user supplies manually.

---

# 3. TECHNOLOGY STACK

## Backend
- Python 3.11
- **FastAPI** (replaces Streamlit as the application framework)
- Uvicorn (ASGI server)
- OpenCV
- FFmpeg
- NumPy
- httpx or requests, for portal health checks and lightweight HTML resolution
- Pydantic, for schema validation

## Frontend
- Plain **HTML5 + CSS3 + vanilla JavaScript** (or a lightweight framework only if there's a clear reason — do not pull in a heavy SPA framework just for this)
- **Leaflet.js** (or MapLibre GL JS) with OpenStreetMap tiles, for the Indonesia map — no API key required, no vendor lock-in
- A marker-clustering plugin (e.g. Leaflet.markercluster), so hundreds of markers across Indonesia stay legible at a national zoom level
- `hls.js` for HLS/M3U8 playback where browsers don't support it natively
- A responsive CSS approach (CSS Grid/Flexbox + media queries) — mobile-first, tested at common breakpoints (phone, tablet, desktop, ultra-wide)

## Computer Vision
- Ultralytics YOLO, pretrained lightweight model for the initial baseline

## Utilities
- python-dotenv
- logging
- time
- threading or asyncio where appropriate (FastAPI is async-native — prefer asyncio over threading for I/O-bound work like portal health checks)

## Testing
- pytest (backend)
- Keep dependencies minimal; avoid installing multiple large AI frameworks or multiple mapping libraries without a clear technical reason.

---

# 4. PROJECT ARCHITECTURE

Create a modular project structure separating backend and frontend cleanly, since they are now two different runtimes.

```
CCTV-Vision/
│
├── backend/
│   ├── app/
│   │   ├── main.py                  # FastAPI entrypoint, mounts frontend, includes routers
│   │   ├── config.py                # settings.py equivalent
│   │   ├── models.py                # Pydantic schemas (source, status, resolved stream, etc.)
│   │   │
│   │   ├── core/
│   │   │   ├── source_registry.py   # load/query/extend the CCTV source registry
│   │   │   ├── stream_resolver.py   # portal URL -> resolved stream (HLS/MJPEG/iframe/unresolved)
│   │   │   ├── stream_manager.py    # connect/read/reconnect for a resolved source (webcam/file/stream)
│   │   │   ├── video_reader.py
│   │   │   ├── frame_processor.py
│   │   │   └── performance_monitor.py
│   │   │
│   │   ├── detection/
│   │   │   ├── detector.py
│   │   │   ├── model_manager.py
│   │   │   └── vehicle_counter.py
│   │   │
│   │   ├── api/
│   │   │   └── routes.py            # REST endpoints consumed by the frontend
│   │   │
│   │   ├── data/
│   │   │   └── sources.json         # the extensible source registry (seed list from Section 2.1)
│   │   │
│   │   └── utils/
│   │       ├── logger.py
│   │       └── validators.py
│   │
│   ├── tests/
│   │   ├── test_source_registry.py
│   │   ├── test_stream_resolver.py
│   │   ├── test_stream_manager.py
│   │   ├── test_video_reader.py
│   │   └── test_detector.py
│   │
│   └── requirements.txt
│
├── frontend/
│   ├── index.html
│   ├── css/
│   │   ├── variables.css            # theme tokens (dark theme, colors, spacing)
│   │   ├── layout.css               # responsive grid/flex layout
│   │   └── components.css           # map panel, video panel, cards, badges
│   ├── js/
│   │   ├── map.js                   # Leaflet init, markers, clustering, status colors
│   │   ├── player.js                # hls.js / mjpeg / iframe player logic + graceful fallback
│   │   ├── api.js                   # fetch wrappers for backend endpoints
│   │   └── app.js                   # app bootstrap, event wiring
│   └── assets/
│       └── icons/
│
├── logs/
├── models/
├── experiments/
│
├── .env.example
├── .gitignore
├── requirements.txt
├── README.md
└── PROJECT_STATUS.md
```

You may adjust the structure if necessary, but preserve the backend/frontend separation and the clear separation between modules within each.

---

# 5. DEVELOPMENT PHASES

## PHASE 1 — SOURCE REGISTRY & STREAM RESOLUTION FEASIBILITY

Highest priority. This replaces the old single-camera feasibility phase.

Requirements:

1. Implement `source_registry.py`: load `sources.json`, query by province/city/category, add new entries without touching code.
2. Implement `stream_resolver.py`: given a portal URL, attempt to discover a playable stream endpoint via lightweight HTML/JS inspection (no headless browser needed for v1 unless a portal truly requires it — note that requirement explicitly if discovered rather than silently failing).
   - Classify each resolution attempt as: `hls`, `mjpeg`, `iframe_embed`, or `unresolved`.
   - Different portals need different resolver strategies (e.g. a `lewatmana` adapter, a `bpjt` adapter that needs a `id_ruas` parameter, a `generic` fallback). Design for pluggable per-portal adapters rather than one monolithic parser.
3. Implement `stream_manager.py` with the same consistent interface as before, now operating on a *resolved* stream rather than assuming the portal URL is directly playable:

   ```
   connect(source)
   read()
   is_connected()
   reconnect()
   release()
   ```

4. Support, in addition to resolved public portals:
   - Local webcam input.
   - Local video file input.
   - Any manually supplied authorized direct stream URL.
5. Detect and distinguish, per source: Connected / Connecting / Stream unavailable / Invalid source / Connection timeout / Stream interrupted / Disconnected / Unresolved (new — portal reachable but no playable stream could be found).
6. Never silently pretend a source works. If a portal's stream cannot be resolved or connected, the UI must say so plainly and link back to the original portal for manual viewing.
7. Measure, per source: connection time, frame width/height, approximate FPS, frame retrieval latency, reconnection attempts, total connection duration, and resolution method used.
8. Rate-limit and timeout every outbound check so one slow/dead portal never blocks the rest of the registry from loading.

Do not build the full map dashboard until this resolver + manager path is proven end-to-end for at least a handful of real sources from Section 2.1.

---

## PHASE 2 — REAL-TIME VIDEO PROCESSING

Unchanged in substance from the original brief, now applied per-selected-source rather than a single fixed source:

1. Retrieve frames continuously for the currently selected/active source(s).
2. Avoid unnecessary frame buffering; prevent memory leaks.
3. Handle interrupted streams per-source without taking down the whole backend.
4. Provide controlled frame skipping when processing is slower than the input stream.
5. Keep the dashboard responsive even while a feed is actively processing.
6. Display the latest available frame; implement a configurable processing interval.
7. Since many sources may be registered but only a few actively viewed, **only decode/process frames for sources the user currently has open** — do not run inference on every registered camera simultaneously by default.

---

## PHASE 3 — OBJECT DETECTION

Unchanged from the original brief:

1. Load the model once; reuse during inference.
2. Configurable confidence and IoU thresholds.
3. Display bounding boxes, class labels, confidence scores.
4. Allow enabling/disabling detection per active feed.
5. Handle inference errors safely without crashing the stream.

Initial target classes: Car, Motorcycle, Bus, Truck, Bicycle, Person — using the actual classes of the selected pretrained model; never claim a class is supported if the model doesn't have it.

Keep the detection model replaceable (YOLO, RT-DETR, etc.) for future comparison. Do not fine-tune weights in this initial implementation.

---

## PHASE 4 — VEHICLE COUNTING

Unchanged from the original brief:

- Count detected vehicles by class, per frame, for the active source.
- Clearly distinguish per-frame detection count from unique vehicle count.
- Unique counting requires tracking and is a later phase — do not claim per-frame counts represent unique vehicle totals.

---

## PHASE 5 — WEB DASHBOARD (RESPONSIVE, MAP-FIRST)

Build a FastAPI-served, responsive HTML/CSS/JS dashboard. This fully replaces the Streamlit dashboard from the original brief.

### A. Header
- Application name: CCTV Vision.
- Subtitle: Nationwide Public CCTV Monitoring & Computer Vision Research Platform.
- Overall system status (e.g. "X sources online / Y total registered").

### B. Map Panel (primary element)
- Interactive map of Indonesia (Leaflet.js + OpenStreetMap), centered on Indonesia by default.
- Marker per registered source, clustered by proximity/zoom level.
- Marker color/icon encodes status: connected (green), unresolved (grey), offline/error (red), connecting (yellow).
- Clicking a marker opens the Video Panel for that source.
- A filter/search control: by province, city, category (ATCS kota / toll road / national aggregator), and status.

### C. Video Panel
- Shows the live feed for the selected source when resolvable (HLS via `hls.js`, MJPEG via refreshing `<img>`, or embeddable iframe).
- When unresolved: a clear message plus a button/link to open the original portal in a new tab — never a fake or placeholder player.
- Start / Stop / Reconnect controls.
- Connection status badge.

### D. Detection Configuration (applies to the active feed)
- Enable/disable object detection.
- Confidence threshold.
- IoU threshold.
- Frame processing interval.

### E. Performance Metrics (per active feed)
- Current FPS, average FPS, inference latency, frame retrieval latency, frame resolution, connection uptime.

### F. Detection Results (per active feed)
- Total detections in current frame; counts by class (cars, motorcycles, buses, trucks, bicycles, persons).

### G. System Logs
- Connection events, errors, reconnection events, detection status, resolver outcomes.

### Responsive requirements (explicit, since this was the point of moving off Streamlit)
- **Desktop/wide**: map and video panel side-by-side; metrics and logs in side panels or below.
- **Tablet**: map full-width on top, video panel and controls below, in a single scrollable column or two-column grid depending on available width.
- **Mobile**: map takes most of the screen; selecting a source opens the video panel as a bottom sheet or full-screen view, with a clear back/close control to return to the map. Avoid any fixed-pixel layout that assumes desktop width; use relative units, flexible grids, and test at common phone widths (e.g. ~360–430px).
- Use a dark theme by default; prioritize readability and functionality over decoration, consistent with the original brief.
- Respect safe-area insets on mobile (notches, home indicators) if served as a standalone web page people might add to their home screen.

---

# 6. PERFORMANCE EVALUATION

Unchanged from the original brief — implement from the beginning, per active source:

1. Frame processing FPS.
2. Model inference latency.
3. Video frame retrieval latency.
4. Total processing latency.
5. CPU utilization where available.
6. RAM usage.
7. Frame resolution.
8. Stream uptime.
9. **New:** resolver success rate across the registry (what fraction of registered portals currently resolve to a playable stream) — useful as a standalone metric for the thesis, since it quantifies how much of "nationwide coverage" is actually usable at any given time.

Do not fabricate metrics or hardcode performance values. Distinguish source video FPS, processing FPS, and model inference FPS. Record metrics with timestamps. Prepare CSV export for experimental observations.

---

# 7. RESEARCH-ORIENTED DESIGN

Unchanged in spirit from the original brief, with the registry itself now also being a research artifact worth tracking. Keep configurable: model architecture/weights, input resolution, confidence/IoU thresholds, frame processing interval, source selection, device (CPU/GPU).

Experiment configuration example:

```json
{
  "experiment_name": "baseline_vehicle_detection",
  "source_id": "atcs-padang",
  "model": "yolo_baseline",
  "confidence_threshold": 0.5,
  "input_resolution": 640,
  "device": "auto"
}
```

Experiment log should contain: Experiment ID, date/time, model name, configuration, source type and ID, processing performance, detection results, and (new) resolver status at time of experiment — since source availability nationwide is not constant, and that variability is itself worth documenting.

Do not claim the initial prototype is already a novel research contribution; the research gap and methodology are determined after the literature review.

---

# 8. PRIVACY AND DATA GOVERNANCE

Unchanged, and if anything more important now that scope is nationwide:

- Do not identify individuals; do not perform facial recognition; do not infer sensitive personal attributes.
- Do not save raw CCTV footage by default; provide a config option to disable frame recording entirely (default: disabled).
- Do not expose private stream credentials — not applicable to in-scope sources since none require authentication, but still guard against accidentally logging transient tokens embedded in public HLS manifests.
- Only integrate sources whose public viewing is intended by their operator (government ATCS portals, established public aggregators) — avoid sources that look public only by accident (e.g., a misconfigured private camera indexed by a search engine) if that ever comes up during resolver discovery; when in doubt, exclude and flag for manual review rather than include.
- The research focuses on traffic objects, not identifying people.

---

# 9. DEVELOPMENT WORKFLOW

Work incrementally. Do not generate the entire application blindly.

STEP 1: Inspect the development environment (Python version, pip, FFmpeg, OpenCV compatibility, GPU availability, Node.js only if a frontend build step is actually needed — prefer none).

STEP 2: Create the project structure (Section 4).

STEP 3: Create a Python virtual environment.

STEP 4: Install the minimum required backend dependencies.

STEP 5: Implement `source_registry.py` and seed `sources.json` from Section 2.1.

STEP 6: Implement `stream_resolver.py` with a `generic` adapter first, then one or two source-specific adapters (e.g. `lewatmana`, `bpjt`); report real resolution results per seed source, including failures.

STEP 7: Implement `stream_manager.py` on top of resolved sources; test with webcam and local video file first (fully controllable, no external dependency).

STEP 8: Test continuous reading against whichever seed sources actually resolved in Step 6; document which did and didn't, and why.

STEP 9: Build the FastAPI backend (`main.py`, `api/routes.py`) exposing the registry, resolver, and status endpoints.

STEP 10: Build the responsive frontend: map first (Leaflet + markers from the registry endpoint), then the video panel, then the rest of the dashboard sections.

STEP 11: Integrate the baseline YOLO detector on the active-feed path only.

STEP 12: Run tests (backend) and manual responsive checks (frontend, at least phone/tablet/desktop widths) and document the results.

After each major step: explain what was implemented, list files created/modified, run relevant tests, report actual results, identify unresolved problems, update `PROJECT_STATUS.md`. Do not proceed to the next phase if the current phase has critical unresolved errors.

---

# 10. WINDOWS ENVIRONMENT

Target development environment is Windows. Use Windows-compatible commands throughout; do not assume the `py` launcher is available — use `python`.

```
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

Running the backend (serves the API and the static frontend):

```
uvicorn backend.app.main:app --reload --host 0.0.0.0 --port 8000
```

If the frontend is served separately during development (e.g. a simple static server) instead of mounted by FastAPI, document both options in the README and default to the simpler single-process option (FastAPI serving the static frontend) unless there's a clear reason to split them.

Handle Windows paths correctly throughout (use `pathlib.Path`, avoid hardcoded `/`-only paths in Python).

---

# 11. DOCUMENTATION

`README.md` should contain: project overview, architecture (including the backend/frontend split), prerequisites, installation, environment setup, running the application, how to add a new CCTV source to the registry, configuring video sources, troubleshooting (including "a source shows as unresolved, what do I do"), performance metrics, research development roadmap.

`PROJECT_STATUS.md` should contain: current development phase, completed features, features under development, test results, **registry coverage snapshot (how many sources registered, how many currently resolving)**, known limitations, next steps.

---

# 12. IMPORTANT IMPLEMENTATION RULES

1. Prioritize a working registry + resolver + stream connection over visual polish.
2. Never fabricate CCTV accessibility or nationwide coverage — the registry is honestly partial and growable, always.
3. Never fabricate performance or resolver-success metrics.
4. Never hardcode an individual camera's stream URL that has not been verified at runtime by the resolver.
5. Never assume a portal's web page is itself a direct video stream.
6. Never bypass access restrictions, authentication, CAPTCHAs, or anti-bot protections, for any source, ever — "no authentication needed" scopes the project to sources already open to the public, it is not permission to circumvent sources that aren't.
7. Avoid unnecessary abstractions; avoid a heavy frontend framework unless there's a clear reason.
8. Write maintainable, modular, type-hinted Python code; add error handling and useful logging.
9. Keep dependencies minimal on both backend and frontend.
10. Do not implement facial recognition; do not store raw footage by default.
11. Explain technical decisions, especially trade-offs in the resolver (what it can and can't automatically discover, and why).
12. Design every layout for mobile, tablet, and desktop — a feature that only works on a wide desktop screen is not done yet.

---

# FIRST TASK

Start with PHASE 1 only, now scoped to the registry + resolver, not a single camera.

1. Inspect the Windows development environment.
2. Create the project structure (Section 4), with backend/ and frontend/ separated.
3. Implement `source_registry.py` and seed `sources.json` using the table in Section 2.1 (re-verify each URL is still live and still public before trusting it — portals change).
4. Implement `stream_resolver.py` with a `generic` adapter and report, honestly, which seed sources resolve to a playable stream and which don't, and why.
5. Implement `stream_manager.py` with the same interface as before, operating on resolved sources, local webcam, and local video file.
6. Read frames continuously from whatever did resolve; measure frame retrieval latency.
7. Recover gracefully from connection failures, per source.

Do not start building the full map dashboard or the YOLO detection path until the registry + resolver + stream manager path has been tested against real seed sources and the results are documented.

At the end, provide a concise development report: which seed sources actually resolved, actual test results, and the next required action.