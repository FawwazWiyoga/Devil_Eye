"""SQLite time-series store for traffic observations & short-term prediction."""

from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from backend.app.utils.logger import get_logger

logger = get_logger("history_store")


class TrafficHistoryStore:
    """Lightweight SQLite time-series logger for thesis data & trend analysis."""

    def __init__(self, db_path: Path | str) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=5.0)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS traffic_observations (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    recorded_at_utc TEXT NOT NULL,
                    local_hour INTEGER NOT NULL,
                    source_id TEXT NOT NULL,
                    source_name TEXT NOT NULL,
                    city TEXT NOT NULL,
                    vehicle_count INTEGER NOT NULL,
                    person_count INTEGER NOT NULL,
                    total_detections INTEGER NOT NULL,
                    density_score REAL NOT NULL,
                    status TEXT NOT NULL,
                    weather_desc TEXT DEFAULT '',
                    temp_c REAL,
                    analysis_mode TEXT DEFAULT 'snapshot'
                )
                """
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_obs_source_time "
                "ON traffic_observations(source_id, recorded_at_utc)"
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_obs_city_hour "
                "ON traffic_observations(city, local_hour)"
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS watchlist_cameras (
                    source_id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    city TEXT NOT NULL,
                    country TEXT DEFAULT 'Indonesia',
                    portal_url TEXT DEFAULT '',
                    resolution_type TEXT DEFAULT '',
                    resolved_stream_url TEXT DEFAULT '',
                    added_at_utc TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS vault_records (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    created_at_utc TEXT NOT NULL,
                    title TEXT NOT NULL,
                    category TEXT DEFAULT 'analysis',
                    source_id TEXT DEFAULT '',
                    source_name TEXT DEFAULT '',
                    city TEXT DEFAULT '',
                    country TEXT DEFAULT 'Indonesia',
                    status TEXT DEFAULT '',
                    density_score REAL DEFAULT 0.0,
                    vehicle_count INTEGER DEFAULT 0,
                    person_count INTEGER DEFAULT 0,
                    weather_desc TEXT DEFAULT '',
                    model_used TEXT DEFAULT '',
                    summary TEXT DEFAULT '',
                    payload_json TEXT DEFAULT '{}'
                )
                """
            )
            conn.commit()

    def record(
        self,
        *,
        source_id: str,
        source_name: str,
        city: str,
        vehicle_count: int,
        person_count: int,
        total_detections: int,
        density_score: float,
        status: str,
        weather_desc: str = "",
        temp_c: Optional[float] = None,
        analysis_mode: str = "snapshot",
        local_hour: Optional[int] = None,
    ) -> int:
        now_utc = datetime.now(timezone.utc).isoformat(timespec="seconds")
        # Default local hour in WIB (UTC+7)
        if local_hour is None:
            local_hour = (datetime.now(timezone.utc).hour + 7) % 24
        with self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO traffic_observations (
                    recorded_at_utc, local_hour, source_id, source_name, city,
                    vehicle_count, person_count, total_detections,
                    density_score, status, weather_desc, temp_c, analysis_mode
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    now_utc,
                    int(local_hour),
                    source_id,
                    source_name,
                    city,
                    int(vehicle_count),
                    int(person_count),
                    int(total_detections),
                    float(density_score),
                    status,
                    weather_desc or "",
                    float(temp_c) if temp_c is not None else None,
                    analysis_mode,
                ),
            )
            conn.commit()
            return int(cur.lastrowid or 0)

    def get_recent(
        self,
        *,
        source_id: Optional[str] = None,
        city: Optional[str] = None,
        limit: int = 30,
    ) -> List[Dict[str, Any]]:
        clauses: List[str] = []
        params: List[Any] = []
        if source_id:
            clauses.append("source_id = ?")
            params.append(source_id)
        if city:
            clauses.append("LOWER(city) LIKE ?")
            params.append(f"%{city.strip().lower()}%")
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        sql = f"""
            SELECT * FROM traffic_observations
            {where}
            ORDER BY id DESC
            LIMIT ?
        """
        params.append(max(1, min(limit, 200)))
        with self._connect() as conn:
            rows = conn.execute(sql, params).fetchall()
        return [dict(r) for r in rows]

    def get_hourly_trend(
        self, *, city: Optional[str] = None, source_id: Optional[str] = None
    ) -> List[Dict[str, Any]]:
        clauses: List[str] = []
        params: List[Any] = []
        if source_id:
            clauses.append("source_id = ?")
            params.append(source_id)
        if city:
            clauses.append("LOWER(city) LIKE ?")
            params.append(f"%{city.strip().lower()}%")
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        sql = f"""
            SELECT local_hour,
                   COUNT(*) AS samples,
                   ROUND(AVG(density_score), 2) AS avg_score,
                   ROUND(AVG(vehicle_count), 1) AS avg_vehicles
            FROM traffic_observations
            {where}
            GROUP BY local_hour
            ORDER BY local_hour ASC
        """
        with self._connect() as conn:
            rows = conn.execute(sql, params).fetchall()
        return [dict(r) for r in rows]

    def predict_short_term(
        self,
        *,
        city: Optional[str] = None,
        source_id: Optional[str] = None,
        weather_modifier: float = 0.0,
    ) -> Dict[str, Any]:
        """Honest baseline 15–60 min congestion projection using recent trend + BMKG."""
        recent = self.get_recent(source_id=source_id, city=city, limit=12)
        if not recent:
            return {
                "available": False,
                "samples": 0,
                "predicted_status": "Belum Cukup Data",
                "predicted_score": None,
                "trend": "unknown",
                "note": "Belum ada riwayat pengamatan di database untuk membuat prediksi.",
            }

        scores = [float(r["density_score"]) for r in recent]
        avg_recent = sum(scores) / len(scores)

        # Simple slope between newest half and older half
        if len(scores) >= 4:
            mid = len(scores) // 2
            newest_avg = sum(scores[:mid]) / mid
            older_avg = sum(scores[mid:]) / (len(scores) - mid)
            delta = newest_avg - older_avg
        else:
            delta = 0.0

        projected = round(max(0.0, avg_recent + (0.4 * delta) + weather_modifier), 2)
        if projected >= 12.0:
            pred_status = "Macet"
        elif projected >= 5.5:
            pred_status = "Padat"
        else:
            pred_status = "Lancar"

        if delta > 1.0:
            trend = "meningkat"
        elif delta < -1.0:
            trend = "menurun"
        else:
            trend = "stabil"

        confidence = "sedang" if len(scores) >= 6 else "rendah (data awal)"
        return {
            "available": True,
            "samples": len(scores),
            "avg_recent_score": round(avg_recent, 2),
            "weather_modifier": round(weather_modifier, 2),
            "predicted_score": projected,
            "predicted_status": pred_status,
            "trend": trend,
            "confidence": confidence,
            "note": (
                f"Proyeksi 15–60 menit berbasis {len(scores)} pengamatan terbaru "
                f"(tren {trend}) + faktor cuaca BMKG."
            ),
        }

    # --- Watchlist (Kamera Pengawasan) ---

    def add_watchlist(
        self,
        *,
        source_id: str,
        name: str,
        city: str,
        country: str = "Indonesia",
        portal_url: str = "",
        resolution_type: str = "",
        resolved_stream_url: str = "",
    ) -> Dict[str, Any]:
        now_utc = datetime.now(timezone.utc).isoformat(timespec="seconds")
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO watchlist_cameras (
                    source_id, name, city, country, portal_url,
                    resolution_type, resolved_stream_url, added_at_utc
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(source_id) DO UPDATE SET
                    name = excluded.name,
                    city = excluded.city,
                    country = excluded.country,
                    portal_url = excluded.portal_url,
                    resolution_type = excluded.resolution_type,
                    resolved_stream_url = CASE
                        WHEN excluded.resolved_stream_url != '' THEN excluded.resolved_stream_url
                        ELSE watchlist_cameras.resolved_stream_url
                    END
                """,
                (
                    source_id,
                    name,
                    city,
                    country or "Indonesia",
                    portal_url or "",
                    resolution_type or "",
                    resolved_stream_url or "",
                    now_utc,
                ),
            )
            conn.commit()
            row = conn.execute(
                "SELECT * FROM watchlist_cameras WHERE source_id = ?", (source_id,)
            ).fetchone()
        return dict(row) if row else {}

    def list_watchlist(self) -> List[Dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM watchlist_cameras ORDER BY added_at_utc DESC"
            ).fetchall()
        return [dict(r) for r in rows]

    def remove_watchlist(self, source_id: str) -> bool:
        with self._connect() as conn:
            cur = conn.execute(
                "DELETE FROM watchlist_cameras WHERE source_id = ?", (source_id,)
            )
            conn.commit()
            return cur.rowcount > 0

    # --- Vault (Internal Data Storage, Summary & Export) ---

    def add_vault_record(
        self,
        *,
        title: str,
        category: str = "analysis",
        source_id: str = "",
        source_name: str = "",
        city: str = "",
        country: str = "Indonesia",
        status: str = "",
        density_score: float = 0.0,
        vehicle_count: int = 0,
        person_count: int = 0,
        weather_desc: str = "",
        model_used: str = "",
        summary: str = "",
        payload_json: str = "{}",
    ) -> int:
        now_utc = datetime.now(timezone.utc).isoformat(timespec="seconds")
        with self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO vault_records (
                    created_at_utc, title, category, source_id, source_name,
                    city, country, status, density_score, vehicle_count,
                    person_count, weather_desc, model_used, summary, payload_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    now_utc,
                    title,
                    category,
                    source_id,
                    source_name,
                    city,
                    country or "Indonesia",
                    status,
                    float(density_score),
                    int(vehicle_count),
                    int(person_count),
                    weather_desc or "",
                    model_used or "",
                    summary or "",
                    payload_json or "{}",
                ),
            )
            conn.commit()
            return int(cur.lastrowid or 0)

    def list_vault(
        self,
        *,
        category: Optional[str] = None,
        search: Optional[str] = None,
        limit: int = 100,
    ) -> List[Dict[str, Any]]:
        clauses: List[str] = []
        params: List[Any] = []
        if category:
            clauses.append("LOWER(category) = ?")
            params.append(category.strip().lower())
        if search:
            q = f"%{search.strip().lower()}%"
            clauses.append(
                "(LOWER(title) LIKE ? OR LOWER(source_name) LIKE ? OR LOWER(city) LIKE ? OR LOWER(summary) LIKE ?)"
            )
            params.extend([q, q, q, q])
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        sql = f"SELECT * FROM vault_records {where} ORDER BY id DESC LIMIT ?"
        params.append(max(1, min(limit, 500)))
        with self._connect() as conn:
            rows = conn.execute(sql, params).fetchall()
        return [dict(r) for r in rows]

    def delete_vault_record(self, record_id: int) -> bool:
        with self._connect() as conn:
            cur = conn.execute(
                "DELETE FROM vault_records WHERE id = ?", (int(record_id),)
            )
            conn.commit()
            return cur.rowcount > 0

    def get_vault_summary(self) -> Dict[str, Any]:
        with self._connect() as conn:
            total = int(conn.execute("SELECT COUNT(*) FROM vault_records").fetchone()[0])
            obs_total = int(conn.execute("SELECT COUNT(*) FROM traffic_observations").fetchone()[0])
            watch_total = int(conn.execute("SELECT COUNT(*) FROM watchlist_cameras").fetchone()[0])
            avg_score_row = conn.execute("SELECT AVG(density_score) FROM vault_records").fetchone()[0]
            status_rows = conn.execute(
                "SELECT status, COUNT(*) AS cnt FROM vault_records WHERE status != '' GROUP BY status"
            ).fetchall()
            city_rows = conn.execute(
                "SELECT city, COUNT(*) AS cnt FROM vault_records WHERE city != '' GROUP BY city ORDER BY cnt DESC LIMIT 5"
            ).fetchall()
        return {
            "total_vault_records": total,
            "total_observations": obs_total,
            "watchlist_count": watch_total,
            "avg_density_score": round(float(avg_score_row), 2) if avg_score_row is not None else 0.0,
            "by_status": {str(r["status"]): int(r["cnt"]) for r in status_rows},
            "top_cities": [{"city": str(r["city"]), "count": int(r["cnt"])} for r in city_rows],
        }
