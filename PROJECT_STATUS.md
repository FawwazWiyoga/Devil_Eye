# PROJECT STATUS — CCTV Vision (v2.2)

**Last Updated**: 2026-12-22
**Current Development Phase**: v2.2 — Left Sidebar Navigation, Explainable AI, BMKG Weather & Floating AI Dock

---

## 1. Completed Features

- **Explainable AI & BMKG Weather (`backend/app/core/`)**:
  - `weather_bmkg.py`: Fetches live public weather forecasts from BMKG (`https://api.bmkg.go.id/publik/prakiraan-cuaca`) with 5-minute caching for 4 Sumatera Barat cities: Kota Padang (`13.71.01.1001`), Kota Bukittinggi (`13.75.01.1001`), Kota Solok (`13.72.01.1001`), Kab. Pesisir Selatan (`13.01.02.2001`).
  - `explainable_ai.py`: Transparent rule-based traffic congestion analyzer (`Lancar` / `Padat` / `Macet`) using weighted PCU object scoring (`bus/truck ×2.5, car ×1.0, motorcycle ×0.4, bicycle ×0.3, person ×0.1`) plus BMKG weather risk adjustment. Grounded Q&A engine answers questions in Indonesian without external paid API keys or fabricated metrics.
  - New API endpoints in `api/routes.py`: `GET /api/weather`, `GET /api/ai/explain`, `POST /api/ai/chat`.
- **Major UI Revision (`frontend/`)**:
  - **Left Sidebar Navigation** (`layout.css`, `index.html`): Responsive drawer on mobile with 3 clear sections:
    1. **Jelajahi Kamera** — Multi-View Sumbar wall (`1×1`, `2×2`, `3×3`, `4×4`) + Peta Sebaran Leaflet toggle.
    2. **AI** — Explainable AI chat workspace, live congestion score breakdown card, BMKG weather grid, and quick prompt chips.
    3. **Pemantauan Kondisi Model** — Active AI inspection stage, YOLO/RT-DETR configuration, real-time FPS/latency/CPU/RAM telemetry, per-frame detection breakdown, CSV/JSON export, registry table, and system logs.
  - **Floating Bottom-Center AI Dock**: Always accessible at bottom-center; typing or submitting smoothly expands and navigates straight into the **AI** view.

---

## 2. Verification Results (2026-12-22)

- `.\.venv\Scripts\python.exe -m pytest backend/tests -v`: **13 passed in 4.03s**
- `GET /api/weather`: **HTTP 200** — 4/4 Sumatera Barat cities live from BMKG (`Kota Padang`, `Kota Bukittinggi`, `Kota Solok`, `Kab. Pesisir Selatan`)
- `GET /api/ai/explain`: **HTTP 200** — honest `Belum Ada Data` state when no AI inspection stream is active
- `POST /api/ai/chat`: **HTTP 200** — returns combined XAI reasoning + BMKG forecast
- XAI congestion unit check (`car=8, motorcycle=10, bus=1, truck=1, person=4`, rain): `Macet` (`score=17.7`)

---

## 3. How to Run

*(Use `python -m uvicorn` if the `.venv` folder was moved/renamed):*
```powershell
.\.venv\Scripts\python.exe -m uvicorn backend.app.main:app --reload --host 0.0.0.0 --port 8000
```
Open `http://localhost:8000`.
