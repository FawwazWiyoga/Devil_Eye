# PROJECT STATUS — CCTV Vision (v2)

**Last Updated**: 2026-12-18
**Current Development Phase**: v2 Architecture Complete (Registry + Resolver + FastAPI + Responsive Map-First Dashboard)

---

## 1. Completed Features

- **Backend (`backend/app/`)**:
  - `source_registry.py` + `data/sources.json`: 13 seeded public Indonesian CCTV portals, filterable by province/city/category/status and extensible via UI/API without code changes.
  - `stream_resolver.py`: Pluggable adapters (`generic`, `solok`, `lewatmana`, `bpjt`) with per-host rate limiting, timeouts, and honest classification (`hls`, `mjpeg`, `iframe_embed`, `direct`, `unresolved`).
  - `stream_manager.py`, `video_reader.py`, `frame_processor.py`, `performance_monitor.py`: Unified connection lifecycle, low-latency latest-frame capture, controlled frame skipping, telemetry, and CSV/JSON experiment export.
  - `detection/`: `ModelManager`, `UltralyticsDetector` (YOLO/RT-DETR), and per-frame `VehicleCounter`.
  - `api/routes.py` & `main.py`: FastAPI REST + MJPEG endpoints serving `frontend/` at `/`.
- **Frontend (`frontend/`)**:
  - Responsive dark-themed HTML5/CSS3/vanilla JS dashboard with Leaflet.js + MarkerCluster Indonesia map, filter bar, mobile sheet view, MJPEG/HLS/iframe player, unresolved portal fallback button, detection config, metrics, counts, and live logs.

---

## 2. Registry Coverage Snapshot (Live Probe 2026-12-18)

Seeded portals tested: **13**
- **Resolved (`hls`, HTTP 200)**: **1** (`diskominfo-solok-sry01` — *CCTV Area Publik Kota Solok / Simpang Surya 1* via `solok` adapter).
- **Reachable (HTTP 200) but `unresolved` (dynamic JS / requires `id_ruas` or map selection)**: **7** (`jakarta-smart-city`, `lewatmana-national`, `bpjt-toll-cctv`, `binamarga-pu-tol`, `atcs-bandung-pelindung`, `atcs-dishub-bandung`, `cctv-kanjeng-gresik`).
- **Unreachable**: **5** (`atcs-dki-jakarta` SSL self-signed cert, `kemenhub-mudik` HTTP 404, `atcs-kota-cirebon` HTTP 404, `atcs-kota-padang` timeout, `cctv-kota-yogyakarta` DNS failure).
- **Seed resolver success rate**: **1 / 13 (7.7%)** — reported honestly without fabrication.

---

## 3. Test Results

- `.\.venv\Scripts\python.exe -m pytest backend/tests -v`: **13 passed in 6.62s**
  - `test_api.py` (1), `test_detector.py` (3), `test_source_registry.py` (2), `test_stream_manager.py` (3), `test_stream_resolver.py` (3), `test_video_reader.py` (1).
- Live Uvicorn startup check (`uvicorn backend.app.main:app --host 127.0.0.1 --port 8000`):
  - `GET /api/health` -> `200 OK` (`status=ok`, `total_registered=13`)
  - `GET /` -> `200 OK`

---

## 4. Known Limitations

- Many regional ATCS portals load streams dynamically via client-side JavaScript or WebSockets and therefore remain honestly marked `unresolved` with a direct link to the official portal.
- Host machine runs on CPU (`nvidia-smi` not available), so YOLO inference runs on CPU.
- Per-frame counting only; unique vehicle counting requires multi-object tracking in a later thesis phase.

---

## 5. Next Steps

1. Run the server:
   ```powershell
   .\.venv\Scripts\Activate.ps1
   uvicorn backend.app.main:app --reload --host 0.0.0.0 --port 8000
   ```
2. Open `http://localhost:8000`, click the **Kota Solok** marker (`Simpang Surya 1`) on the map to verify live HLS + YOLO detection, and test **Check All Portals** and responsive widths.
