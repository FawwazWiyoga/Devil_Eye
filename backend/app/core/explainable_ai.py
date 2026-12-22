"""Explainable AI (XAI) traffic congestion analyzer & grounded Q&A engine.

Produces transparent, rule-based explanations from live YOLO detections,
BMKG weather context, registry status, and model performance metrics.
No external paid LLM key is required and no metrics are ever fabricated.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from backend.app.core.weather_bmkg import fetch_bmkg_weather, normalize_city

# Transparent Passenger Car Unit (PCU) / density weights per COCO class
CLASS_WEIGHTS: Dict[str, float] = {
    "bus": 2.5,
    "truck": 2.5,
    "car": 1.0,
    "motorcycle": 0.4,
    "bicycle": 0.3,
    "person": 0.1,
}

CLASS_LABELS_ID: Dict[str, str] = {
    "car": "mobil",
    "motorcycle": "sepeda motor",
    "bus": "bus",
    "truck": "truk",
    "bicycle": "sepeda",
    "person": "orang/pejalan kaki",
}


def analyze_traffic_state(
    counts_by_class: Optional[Dict[str, int]],
    total_detections: int = 0,
    is_streaming: bool = False,
    source_name: str = "",
    weather: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Compute a transparent, explainable traffic density assessment."""
    counts = {k: int((counts_by_class or {}).get(k, 0)) for k in CLASS_WEIGHTS}
    weighted_contributions: List[Dict[str, Any]] = []
    vehicle_total = (
        counts["car"] + counts["motorcycle"] + counts["bus"] + counts["truck"]
    )
    raw_score = 0.0

    for cls_key, weight in CLASS_WEIGHTS.items():
        qty = counts[cls_key]
        contrib = round(qty * weight, 2)
        raw_score += contrib
        if qty > 0:
            weighted_contributions.append(
                {
                    "class": cls_key,
                    "label_id": CLASS_LABELS_ID[cls_key],
                    "count": qty,
                    "weight": weight,
                    "contribution": contrib,
                }
            )

    weighted_contributions.sort(key=lambda x: x["contribution"], reverse=True)
    weather_mod = 0.0
    if weather and weather.get("available"):
        weather_mod = float(
            (weather.get("traffic_impact") or {}).get("score_modifier", 0.0)
        )

    final_score = round(raw_score + weather_mod, 2)

    if not is_streaming and total_detections == 0:
        status = "Belum Ada Data"
        severity = "idle"
        summary = (
            "Belum ada kamera yang menjalankan deteksi AI aktif. "
            "Pilih kamera di menu Jelajahi Kamera lalu tekan tombol AI untuk melihat analisis."
        )
        reasons = [
            "Pipeline deteksi YOLO hanya dijalankan saat pengguna mengaktifkan inspeksi pada satu kamera agar CPU tetap ringan."
        ]
    else:
        if final_score >= 12.0 or vehicle_total >= 16:
            status = "Macet"
            severity = "err"
            base_desc = "Kepadatan tinggi terindikasi macet"
        elif final_score >= 5.5 or vehicle_total >= 7:
            status = "Padat"
            severity = "warn"
            base_desc = "Arus lalu lintas terpantau padat"
        else:
            status = "Lancar"
            severity = "ok"
            base_desc = "Arus lalu lintas terpantau lancar"

        loc_str = f" di {source_name}" if source_name else ""
        dominant = (
            f"{weighted_contributions[0]['count']} {weighted_contributions[0]['label_id']}"
            if weighted_contributions
            else "0 objek target"
        )
        summary = (
            f"{base_desc}{loc_str} dengan skor kepadatan berbobot {final_score} "
            f"(total {total_detections} objek terdeteksi, didominasi {dominant})."
        )

        reasons = [
            f"Perhitungan transparan (bobot PCU): skor objek = {round(raw_score, 2)} "
            f"(bus/truk ×2.5, mobil ×1.0, motor ×0.4, sepeda ×0.3, orang ×0.1).",
            f"Jumlah kendaraan bermotor pada frame terbaru: {vehicle_total} unit "
            f"({counts['car']} mobil, {counts['motorcycle']} motor, {counts['bus']} bus, {counts['truck']} truk), "
            f"ditambah {counts['bicycle']} sepeda dan {counts['person']} orang.",
        ]
        if weather and weather.get("available"):
            w_desc = weather.get("weather_desc", "-")
            w_note = (weather.get("traffic_impact") or {}).get("factor_note", "")
            reasons.append(
                f"Faktor cuaca BMKG ({weather.get('city')}): {w_desc} "
                f"(penyesuaian risiko +{weather_mod}). {w_note}"
            )
        reasons.append(
            "Catatan kejujuran ilmiah: angka ini berbasis deteksi per-frame (bukan jumlah kendaraan unik lintas waktu/tracking)."
        )

    return {
        "status": status,
        "severity": severity,
        "source_name": source_name or "Belum dipilih",
        "density_score": final_score,
        "raw_object_score": round(raw_score, 2),
        "weather_modifier": weather_mod,
        "vehicle_count": vehicle_total,
        "person_count": counts["person"],
        "total_detections": total_detections,
        "counts_by_class": counts,
        "contributions": weighted_contributions,
        "thresholds": {"lancar": "< 5.5", "padat": "5.5 – 11.9", "macet": "≥ 12.0"},
        "summary": summary,
        "reasons": reasons,
    }


def _detect_city_from_question(question: str, fallback_city: Optional[str] = None) -> str:
    found = normalize_city(question)
    if found:
        return found
    if fallback_city:
        norm = normalize_city(fallback_city)
        if norm:
            return norm
    return "Kota Padang"


async def answer_user_question(
    question: str,
    *,
    is_streaming: bool,
    source_name: str,
    source_city: Optional[str],
    counts_by_class: Optional[Dict[str, int]],
    total_detections: int,
    performance: Optional[Dict[str, Any]],
    detection_config: Dict[str, Any],
    registry_summary: Dict[str, Any],
) -> Dict[str, Any]:
    """Generate a grounded, explainable Indonesian answer to the user's query."""
    q = (question or "").strip()
    ql = q.lower()
    target_city = _detect_city_from_question(ql, fallback_city=source_city)

    wants_weather = any(
        k in ql
        for k in ("cuaca", "hujan", "bmkg", "suhu", "angin", "panas", "mendung", "weather")
    )
    wants_traffic = any(
        k in ql
        for k in (
            "macet",
            "lancar",
            "padat",
            "kendaraan",
            "mobil",
            "motor",
            "orang",
            "ramai",
            "lalu lintas",
            "jelas",
            "kenapa",
            "mengapa",
            "traffic",
            "analisis",
        )
    )
    wants_model = any(
        k in ql
        for k in ("model", "yolo", "fps", "latency", "latensi", "cpu", "ram", "performa", "gpu")
    )
    wants_camera = any(
        k in ql
        for k in ("kamera", "cctv", "berapa", "aktif", "online", "kota", "sumbar", "daftar")
    )

    weather = await fetch_bmkg_weather(target_city) if (wants_weather or wants_traffic or not (wants_model or wants_camera)) else None
    xai = analyze_traffic_state(
        counts_by_class=counts_by_class,
        total_detections=total_detections,
        is_streaming=is_streaming,
        source_name=source_name,
        weather=weather,
    )

    sections: List[str] = []

    if wants_traffic or (not wants_weather and not wants_model and not wants_camera):
        sections.append(f"**Analisis Lalu Lintas (Explainable AI) — {xai['status']}**")
        sections.append(xai["summary"])
        for r in xai["reasons"]:
            sections.append(f"- {r}")

    if wants_weather or (not wants_model and not wants_camera and weather and weather.get("available")):
        if weather and weather.get("available"):
            sections.append(
                f"\n**Prakiraan Cuaca BMKG — {weather['city']} ({weather.get('area_label', '')})**"
            )
            sections.append(
                f"- Kondisi saat ini: **{weather['weather_desc']}**, suhu **{weather.get('temp_c')}°C**, "
                f"kelembapan **{weather.get('humidity_pct')}%**, angin **{weather.get('wind_kmh')} km/j ({weather.get('wind_dir')})**."
            )
            impact = weather.get("traffic_impact") or {}
            sections.append(
                f"- Dampak ke lalu lintas (Risiko {impact.get('level')}): {impact.get('factor_note')}"
            )
            if weather.get("forecast"):
                slots = [
                    f"{f.get('local_datetime', '')[-8:-3]} ({f.get('weather_desc')}, {f.get('temp_c')}°C)"
                    for f in weather["forecast"][:3]
                ]
                sections.append(f"- Prakiraan berikutnya: {' → '.join(slots)}.")
        elif wants_weather:
            sections.append(
                f"\n**Cuaca BMKG — {target_city}**: Data saat ini belum bisa diambil ({weather.get('error', 'timeout') if weather else 'error'})."
            )

    if wants_model:
        perf = performance or {}
        sections.append("\n**Kondisi Model & Performa Sistem**")
        sections.append(
            f"- Model aktif: `{detection_config.get('model_weights', 'yolo11n.pt')}` "
            f"(device: `{detection_config.get('device', 'auto')}`, conf: `{detection_config.get('confidence_threshold')}`, IoU: `{detection_config.get('iou_threshold')}`)."
        )
        if performance:
            sections.append(
                f"- Kecepatan: **{perf.get('processing_fps', 0):.1f} FPS** (inferensi {perf.get('inference_latency_ms', 0):.0f} ms, read {perf.get('frame_retrieval_latency_ms', 0):.0f} ms)."
            )
            sections.append(
                f"- Sumber daya host: CPU **{perf.get('cpu_percent', 0):.0f}%**, RAM **{perf.get('ram_used_mb', 0):.0f} MB**, resolusi **{perf.get('frame_width', 0)}×{perf.get('frame_height', 0)}**."
            )
        else:
            sections.append(
                "- Belum ada inferensi berjalan saat ini. Aktifkan deteksi AI pada salah satu kamera untuk melihat metrik real-time."
            )

    if wants_camera:
        total = registry_summary.get("total_registered", 0)
        connected = registry_summary.get("connected_count", 0)
        cities = ", ".join(registry_summary.get("cities", [])[:6])
        sections.append("\n**Status Jaringan Kamera**")
        sections.append(
            f"- Total sumber terdaftar: **{total}** sumber (**{connected}** berstatus aktif/terhubung)."
        )
        if cities:
            sections.append(f"- Cakupan wilayah saat ini: {cities}.")

    if not sections:
        sections.append(
            "Saya dapat membantu menjelaskan kondisi kemacetan berdasarkan deteksi kendaraan & orang (Explainable AI), "
            "memeriksa prakiraan cuaca BMKG Sumatera Barat (Padang, Bukittinggi, Solok, Pesisir Selatan), "
            "serta memantau performa model YOLO. Coba tanyakan: *\"Apakah jalan ini macet dan kenapa?\"* atau *\"Bagaimana cuaca Bukittinggi hari ini?\"*"
        )

    return {
        "question": q,
        "answer": "\n".join(sections),
        "xai": xai,
        "weather": weather,
        "intent": {
            "traffic": wants_traffic,
            "weather": wants_weather,
            "model": wants_model,
            "camera": wants_camera,
        },
    }
