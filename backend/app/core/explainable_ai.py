"""Explainable AI (XAI) traffic congestion analyzer & grounded Q&A engine.

Produces transparent, rule-based explanations from live YOLO detections
(either from the active inspection stream or an on-demand background snapshot
captured from the matched CCTV camera), BMKG weather context, registry status,
and model performance metrics. Never fabricates data.
"""

from __future__ import annotations

import re
from typing import Any, Callable, Dict, List, Optional, Tuple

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

_STOPWORDS = {
    "apakah", "apa", "bagaimana", "gimana", "berdasarkan", "data", "dari", "di",
    "ke", "dan", "atau", "yang", "ini", "itu", "hari", "sekarang", "saat",
    "macet", "lancar", "padat", "rame", "ramai", "sepi", "traffic", "lalu",
    "lintas", "jalan", "jl", "jln", "daerah", "wilayah", "tempat", "lokasi",
    "cuaca", "hujan", "bmkg", "suhu", "angin", "panas", "mendung", "weather",
    "cctv", "kamera", "cam", "video", "stream", "live", "tolong", "cek",
    "lihat", "tampilkan", "buka", "ada", "berapa", "banyak", "kendaraan",
    "mobil", "motor", "orang", "kenapa", "mengapa", "jelaskan", "jelas",
    "analisis", "kondisi", "status", "model", "yolo", "fps", "cpu", "ram",
    "performa", "latensi", "latency", "dong", "ya", "kah", "nya", "tidak",
    "enggak", "gak", "ga", "sumbar", "sumatera", "barat", "aktif", "online",
}

_ALIASES: List[Tuple[str, str]] = [
    ("balai kota", "balaikota"),
    ("bkt", "bukittinggi"),
    ("pessel", "pesisir selatan"),
    ("simp ", "simpang "),
    ("psr ", "pasar "),
]


def _normalize_query(text: str) -> str:
    s = (text or "").lower()
    for src, dst in _ALIASES:
        s = s.replace(src, dst)
    s = re.sub(r"[^a-z0-9\s]", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def _has_word(text: str, words: Tuple[str, ...]) -> bool:
    for w in words:
        if " " in w:
            if w in text:
                return True
        elif re.search(rf"\b{re.escape(w)}\b", text):
            return True
    return False


def find_matching_sources(
    question: str, sources: List[Any], limit: int = 5
) -> List[Any]:
    """Find registered CCTV sources mentioned in the user's question."""
    norm_q = _normalize_query(question)
    tokens = [
        t for t in norm_q.split() if len(t) >= 3 and t not in _STOPWORDS
    ]
    if not tokens:
        return []

    scored: List[Tuple[int, Any]] = []
    has_non_portal = any(not getattr(s, "id", "").endswith("-portal") for s in sources)
    for src in sources:
        sid_raw = getattr(src, "id", "")
        # Prefer real individual cameras over placeholder portal seed entries
        if has_non_portal and sid_raw.endswith("-portal"):
            continue

        name = _normalize_query(getattr(src, "name", ""))
        city = _normalize_query(getattr(src, "city", ""))
        notes = _normalize_query(getattr(src, "notes", ""))
        sid = _normalize_query(sid_raw.replace("-", " "))
        haystack = f"{name} {city} {sid} {notes}"

        score = 0
        for tok in tokens:
            if re.search(rf"\b{re.escape(tok)}\b", name):
                score += 10
            elif tok in name:
                score += 7
            elif re.search(rf"\b{re.escape(tok)}\b", city):
                score += 5
            elif tok in city:
                score += 3
            elif tok in sid:
                score += 4
            elif tok in haystack:
                score += 1

        # Prefer sources with a resolved HLS stream URL ready to probe/open
        if score > 0 and getattr(src, "resolved_stream_url", None):
            score += 2
        if score > 0:
            scored.append((score, src))

    scored.sort(key=lambda item: item[0], reverse=True)
    # Require at least one meaningful name/city match (score >= 4)
    return [src for sc, src in scored if sc >= 4][:limit]


def get_thresholds_for_source(source_name: str = "") -> Dict[str, Any]:
    """Calibrate congestion thresholds per camera type (honest heuristic baseline)."""
    name = (source_name or "").lower()
    if any(k in name for k in ("balaikota", "kantor", "puskesmas", "rsud", "taman", "pantai", "carocok")):
        return {
            "profile": "area_publik",
            "padat": 3.5,
            "macet": 8.0,
            "padat_veh": 5,
            "macet_veh": 11,
            "label": {"lancar": "< 3.5", "padat": "3.5 – 7.9", "macet": "≥ 8.0"},
        }
    if any(k in name for k in ("pasar", "simpang", "plaza")):
        return {
            "profile": "simpang_pasar",
            "padat": 5.5,
            "macet": 12.0,
            "padat_veh": 7,
            "macet_veh": 16,
            "label": {"lancar": "< 5.5", "padat": "5.5 – 11.9", "macet": "≥ 12.0"},
        }
    return {
        "profile": "default",
        "padat": 5.5,
        "macet": 12.0,
        "padat_veh": 7,
        "macet_veh": 16,
        "label": {"lancar": "< 5.5", "padat": "5.5 – 11.9", "macet": "≥ 12.0"},
    }


def analyze_traffic_state(
    counts_by_class: Optional[Dict[str, int]],
    total_detections: int = 0,
    is_streaming: bool = False,
    source_name: str = "",
    weather: Optional[Dict[str, Any]] = None,
    analysis_mode: str = "live",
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

    calib = get_thresholds_for_source(source_name)
    if not is_streaming and total_detections == 0 and analysis_mode != "snapshot":
        status = "Belum Ada Data"
        severity = "idle"
        summary = (
            "Belum ada kamera yang diperiksa. Tanyakan nama lokasi/jalan "
            "(contoh: *\"apakah jalan balaikota ramai?\"* atau *\"cek pasar alai\"*) "
            "agar sistem otomatis mengambil frame CCTV dan menganalisisnya dengan YOLO."
        )
        reasons = [
            "Sistem akan otomatis mencari kamera sesuai lokasi pertanyaan, mengambil snapshot live, lalu menjalankan deteksi objek di latar belakang."
        ]
    else:
        if final_score >= calib["macet"] or vehicle_total >= calib["macet_veh"]:
            status = "Macet"
            severity = "err"
            base_desc = "Kepadatan tinggi terindikasi macet/sangat ramai"
        elif final_score >= calib["padat"] or vehicle_total >= calib["padat_veh"]:
            status = "Padat"
            severity = "warn"
            base_desc = "Arus lalu lintas terpantau padat/cukup ramai"
        else:
            status = "Lancar"
            severity = "ok"
            base_desc = "Arus lalu lintas/area terpantau lancar (relatif sepi)"

        loc_str = f" di {source_name}" if source_name else ""
        dominant = (
            f"{weighted_contributions[0]['count']} {weighted_contributions[0]['label_id']}"
            if weighted_contributions
            else "0 objek target"
        )
        mode_note = "snapshot live terbaru" if analysis_mode == "snapshot" else "stream aktif"
        summary = (
            f"{base_desc}{loc_str} berdasarkan {mode_note} dengan skor kepadatan berbobot {final_score} "
            f"(total {total_detections} objek terdeteksi, didominasi {dominant})."
        )

        reasons = [
            f"Perhitungan transparan (bobot PCU): skor objek = {round(raw_score, 2)} "
            f"(bus/truk ×2.5, mobil ×1.0, motor ×0.4, sepeda ×0.3, orang ×0.1).",
            f"Rincian deteksi pada frame: {vehicle_total} kendaraan bermotor "
            f"({counts['car']} mobil, {counts['motorcycle']} motor, {counts['bus']} bus, {counts['truck']} truk), "
            f"{counts['bicycle']} sepeda, dan {counts['person']} orang.",
        ]
        if weather and weather.get("available"):
            w_desc = weather.get("weather_desc", "-")
            w_note = (weather.get("traffic_impact") or {}).get("factor_note", "")
            reasons.append(
                f"Faktor cuaca BMKG ({weather.get('city')}): {w_desc} "
                f"(penyesuaian risiko +{weather_mod}). {w_note}"
            )
        reasons.append(
            "Catatan: hasil ini berbasis deteksi per-frame terbaru (bukan total kendaraan unik lintas waktu)."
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
        "thresholds": calib["label"],
        "calibration_profile": calib["profile"],
        "summary": summary,
        "reasons": reasons,
        "analysis_mode": analysis_mode,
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


def _build_human_narrative(
    xai: Dict[str, Any],
    weather: Optional[Dict[str, Any]],
    *,
    matched_name: Optional[str] = None,
    probe_error: Optional[str] = None,
) -> str:
    """Write a warm, natural Indonesian summary like a helpful local friend checking CCTV."""
    loc = matched_name or xai.get("source_name") or "lokasi tersebut"
    counts = xai.get("counts_by_class") or {}
    cars = int(counts.get("car", 0))
    motors = int(counts.get("motorcycle", 0))
    buses = int(counts.get("bus", 0))
    trucks = int(counts.get("truck", 0))
    bikes = int(counts.get("bicycle", 0))
    persons = int(counts.get("person", 0))
    total = int(xai.get("total_detections", 0))
    status = xai.get("status", "Belum Ada Data")

    parts: List[str] = []

    if probe_error:
        parts.append(
            f"Saya sudah menemukan kamera **{loc}**, tapi saat saya coba intip gambar terbarunya barusan, "
            f"sinyalnya lagi agak rewel jadi belum sempat terambil. Tenang, Anda bisa langsung klik tombol di bawah untuk membukanya sendiri."
        )
    elif status == "Belum Ada Data":
        parts.append(
            "Saya belum tahu titik jalan mana yang mau Anda intip nih. "
            "Coba sebutkan nama tempatnya — misalnya *\"Balaikota Padang\"*, *\"Pasar Alai\"*, *\"Bukittinggi\"*, atau *\"Simpang Surya\"* — "
            "nanti langsung saya cekkan gambar terbarunya untuk Anda."
        )
    else:
        # Build natural scene description
        seen_items: List[str] = []
        if cars:
            seen_items.append(f"{cars} mobil")
        if motors:
            seen_items.append(f"{motors} motor")
        if buses:
            seen_items.append(f"{buses} bus")
        if trucks:
            seen_items.append(f"{trucks} truk")
        if bikes:
            seen_items.append(f"{bikes} sepeda")
        if persons:
            seen_items.append(f"{persons} orang")

        if status == "Macet":
            intro = f"Waduh, kalau saya lihat langsung dari kamera **{loc}** barusan, jalanannya kelihatan **lagi padat merayap / macet** nih."
            advice = "Kalau tidak terlalu terburu-buru, mungkin bisa tunggu sebentar atau cari jalur alternatif biar lebih nyaman di jalan."
        elif status == "Padat":
            intro = f"Barusan saya intip kamera **{loc}** — suasananya **lumayan ramai dan cukup padat**, tapi kendaraan masih bisa jalan."
            advice = "Tetap santai dan jaga jarak aman ya kalau mau lewat sini."
        else:
            if total == 0:
                intro = (
                    f"Barusan saya intip kamera **{loc}** — wah, suasananya kelihatan **lengang dan tenang banget** sekarang. "
                    f"Di potongan gambar terbaru belum ada kendaraan atau keramaian yang menonjol melintas."
                )
            else:
                intro = f"Barusan saya intip kamera **{loc}** — kondisi jalanan kelihatan **lancar dan adem**, nggak ada tanda-tanda macet."
            advice = "Nyaman banget kalau mau melintas di area ini sekarang."

        if seen_items:
            if len(seen_items) == 1:
                seen_txt = seen_items[0]
            else:
                seen_txt = ", ".join(seen_items[:-1]) + f" dan {seen_items[-1]}"
            parts.append(f"{intro} Yang kelihatan di layar ada sekitar {seen_txt}. {advice}")
        else:
            parts.append(f"{intro} {advice}")

    # Blend weather naturally like a caring friend
    if weather and weather.get("available"):
        city = weather.get("city", "").replace("Kota ", "").replace("Kab. ", "")
        desc = str(weather.get("weather_desc") or "").lower()
        temp = weather.get("temp_c")
        if "hujan" in desc:
            w_line = f"Di **{city}** sendiri sekarang lagi **{desc}** ({temp}°C) — hati-hati jalanan licin, jangan lupa jas hujan atau payung ya."
        elif "cerah" in desc:
            feel = "hangat" if (temp or 0) >= 28 else "sejuk dan enak"
            w_line = f"Cuaca di **{city}** sekarang lagi **{desc}**, suhunya sekitar **{temp}°C** ({feel} buat beraktivitas di luar)."
        elif "berawan" in desc:
            feel = "adem dan sejuk" if (temp or 0) <= 25 else "cukup nyaman"
            w_line = f"Di **{city}** langitnya lagi **{desc}** dengan suhu sekitar **{temp}°C** — rasanya {feel}."
        else:
            w_line = f"Cuaca di **{city}** saat ini **{desc}** sekitar **{temp}°C**."

        # Check upcoming rain slot
        upcoming_rain = None
        for slot in (weather.get("forecast") or [])[1:4]:
            s_desc = str(slot.get("weather_desc") or "").lower()
            if "hujan" in s_desc or "petir" in s_desc:
                jam = str(slot.get("local_datetime") or "")[-8:-3]
                upcoming_rain = (jam, slot.get("weather_desc"))
                break
        if upcoming_rain and "hujan" not in desc:
            w_line += f" Sedikit info tambahan, sekitar jam **{upcoming_rain[0]}** diprediksi bakal **{upcoming_rain[1].lower()}**, jadi siap-siap saja ya!"
        parts.append(w_line)

    return "\n\n".join(parts)


def detect_navigation_actions(norm_q: str) -> List[Dict[str, str]]:
    """Return clickable dashboard navigation shortcuts when operator asks about menus."""
    actions: List[Dict[str, str]] = []
    if _has_word(norm_q, ("pengawasan", "watchlist", "kumpulkan", "koleksi", "simpan kamera", "pantau")):
        actions.append({"label": "Buka Kamera Pengawasan", "view": "watchlist", "mode": ""})
    if _has_word(norm_q, ("vault", "ekspor", "export", "unduh", "download", "riwayat", "arsip", "simpan data")):
        actions.append({"label": "Buka Vault & Ekspor", "view": "vault", "mode": ""})
    if _has_word(norm_q, ("peta", "map", "dunia", "globe", "style", "satelit", "terrain")):
        actions.append({"label": "Buka Peta Dunia", "view": "explore", "mode": "map"})
    if _has_word(norm_q, ("multiview", "multi view", "grid", "4x4", "3x3", "2x2")):
        actions.append({"label": "Buka Multi-View Sumbar", "view": "explore", "mode": "grid"})
    if _has_word(norm_q, ("model", "yolo", "fps", "tracker", "pelacakan", "performa", "konfigurasi")):
        actions.append({"label": "Buka Pemantauan Kondisi Model", "view": "model", "mode": ""})
    return actions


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
    all_sources: Optional[List[Any]] = None,
    probe_source_fn: Optional[Callable[[Any], Any]] = None,
    ollama_client: Optional[Any] = None,
    vlm_engine: Optional[Any] = None,
    prediction: Optional[Dict[str, Any]] = None,
    session_id: str = "default",
) -> Dict[str, Any]:
    """Generate a grounded, explainable Indonesian answer.

    If the user mentions a location/camera name (e.g. 'balaikota', 'pasar alai',
    'jam gadang', 'simpang surya'), automatically fetches a live snapshot in the
    background, runs YOLO detection, fetches BMKG weather for that city, explains
    the result, and returns direct camera links so the user can open it instantly.
    """
    q = (question or "").strip()
    norm_q = _normalize_query(q)

    wants_weather = _has_word(
        norm_q,
        ("cuaca", "hujan", "bmkg", "suhu", "angin", "panas", "mendung", "weather"),
    )
    wants_traffic = _has_word(
        norm_q,
        (
            "macet", "lancar", "padat", "rame", "ramai", "sepi", "kendaraan",
            "mobil", "motor", "orang", "lalu lintas", "jelas", "jelaskan",
            "kenapa", "mengapa", "traffic", "analisis", "kondisi", "cek",
        ),
    )
    wants_model = _has_word(
        norm_q,
        ("model", "yolo", "fps", "latency", "latensi", "cpu", "ram", "performa", "gpu"),
    )
    wants_camera_list = _has_word(
        norm_q,
        ("berapa", "daftar", "total", "jumlah kamera", "semua kamera", "status jaringan"),
    )
    nav_actions = detect_navigation_actions(norm_q)
    wants_help = _has_word(
        norm_q,
        ("dimana", "di mana", "menu", "cara", "fitur", "navigasi", "vault", "ekspor", "export", "pengawasan", "watchlist", "buka"),
    )

    matched_objects = (
        find_matching_sources(q, all_sources or [], limit=5) if all_sources else []
    )
    matched_payload: List[Dict[str, Any]] = [
        {
            "id": s.id,
            "name": s.name,
            "city": s.city,
            "province": s.province,
            "status": s.status.value if hasattr(s.status, "value") else str(s.status),
            "portal_url": s.portal_url,
            "has_stream": bool(getattr(s, "resolved_stream_url", None)),
        }
        for s in matched_objects
    ]

    snapshot_b64: Optional[str] = None
    heatmap_b64: Optional[str] = None
    temporal_frames_b64: List[str] = []
    tracker_summary: Optional[Dict[str, Any]] = None
    active_source_used: Optional[Dict[str, Any]] = None
    analysis_mode = "live"
    eff_counts = counts_by_class
    eff_total = total_detections
    eff_name = source_name
    eff_city = source_city
    eff_streaming = is_streaming
    probe_error: Optional[str] = None

    # Automatically probe the best-matching camera in the background!
    if matched_objects and probe_source_fn is not None:
        target_src = matched_objects[0]
        active_source_used = matched_payload[0]
        eff_city = target_src.city
        eff_name = f"{target_src.name} ({target_src.city})"
        probe_res = await probe_source_fn(target_src)
        if probe_res and probe_res.get("ok"):
            eff_counts = probe_res.get("counts_by_class", {})
            eff_total = int(probe_res.get("total_detections", 0))
            snapshot_b64 = probe_res.get("snapshot_b64")
            heatmap_b64 = probe_res.get("heatmap_b64")
            temporal_frames_b64 = list(probe_res.get("temporal_frames_b64") or [])
            tracker_summary = probe_res.get("tracker_summary")
            analysis_mode = "snapshot"
            eff_streaming = True
        else:
            probe_error = (probe_res or {}).get("error") or "Stream tidak merespons saat diambil."

    target_city = _detect_city_from_question(norm_q, fallback_city=eff_city)
    weather = (
        await fetch_bmkg_weather(target_city)
        if (wants_weather or wants_traffic or matched_objects or not (wants_model or wants_camera_list))
        else None
    )
    xai = analyze_traffic_state(
        counts_by_class=eff_counts,
        total_detections=eff_total,
        is_streaming=eff_streaming,
        source_name=eff_name,
        weather=weather,
        analysis_mode=analysis_mode,
    )

    sections: List[str] = []
    llm_model_used = "grounded-template"

    # 0. System Navigation & Operator Guide when asked about menus/features
    if wants_help and nav_actions and not matched_objects:
        sections.append(
            "Tentu! Sistem **CCTV Vision** memiliki 5 menu utama di navigasi kiri yang bisa langsung Anda klik (atau gunakan tombol pintas di bawah):"
        )
        sections.append(
            "- **Jelajahi Kamera**: Peta dunia interaktif (dengan style *Dark / Standard / Satellite / Topo / Terrain*) & sub-tab *Multi-View Sumbar*.\n"
            "- **Kamera Pengawasan**: Ruang khusus operator untuk mengumpulkan dan memantau kamera pilihan dari seluruh dunia secara bersamaan.\n"
            "- **AI**: Asisten Explainable AI berbasis **Qwen3-VL-8B-Instruct** (multi-frame temporal, VQA, cuaca BMKG, & navigasi sistem).\n"
            "- **Vault**: Penyimpanan analitik internal (SQLite) untuk melihat ringkasan data, filter riwayat, serta **ekspor CSV / JSON**.\n"
            "- **Pemantauan Kondisi Model**: Inspeksi langsung YOLO/RT-DETR, pelacakan kendaraan unik & kecepatan, FPS/CPU/RAM, dan log sistem."
        )

    # 1. Warm, soulful human-like summary FIRST (powered by Qwen3-VL-8B-Instruct when connected)
    if matched_objects or wants_traffic or wants_weather or (not wants_model and not wants_camera_list and not (wants_help and nav_actions)):
        fallback_text = _build_human_narrative(
            xai,
            weather,
            matched_name=eff_name if matched_objects else None,
            probe_error=probe_error,
        )
        facts = [
            f"Lokasi: {eff_name if matched_objects else xai.get('source_name')}",
            f"Status lalu lintas: {xai['status']} (skor {xai['density_score']})",
            f"Deteksi objek: {xai['counts_by_class']}",
        ]
        if tracker_summary:
            facts.append(
                f"Gerak antar frame (temporal): {tracker_summary.get('motion_state')} "
                f"(kecepatan {tracker_summary.get('avg_speed_px_s', 0)} px/s, "
                f"{tracker_summary.get('unique_vehicles_total', 0)} kendaraan unik)"
            )
        if weather and weather.get("available"):
            facts.append(
                f"Cuaca BMKG {weather['city']}: {weather['weather_desc']}, {weather.get('temp_c')}C, RH {weather.get('humidity_pct')}%"
            )
        if prediction and prediction.get("available"):
            facts.append(
                f"Prediksi 15-60 menit: {prediction.get('predicted_status')} (tren {prediction.get('trend')})"
            )
        if probe_error:
            facts.append(f"Catatan kamera: gagal mengambil snapshot ({probe_error})")

        if vlm_engine is not None:
            gen = await vlm_engine.analyze_with_vlm(
                question=q,
                facts_context="\n".join(facts),
                fallback_narrative=fallback_text,
                frames_b64=temporal_frames_b64,
                session_id=session_id,
            )
            llm_model_used = gen.get("model", "fallback")
            sections.append(gen.get("text", fallback_text))
        elif ollama_client is not None:
            gen = await ollama_client.rewrite_human_narrative(
                question=q,
                facts_context="\n".join(facts),
                fallback_narrative=fallback_text,
            )
            llm_model_used = gen.get("model", "grounded-template")
            sections.append(gen.get("text", fallback_text))
        else:
            sections.append(fallback_text)

    # 2. Clean, human-friendly technical breakdown AFTER
    tech_lines: List[str] = []
    if matched_objects:
        if analysis_mode == "snapshot":
            tech_lines.append(f"- Kamera yang dicek: **{eff_name}** (snapshot live otomatis)")
        else:
            tech_lines.append(f"- Kamera yang cocok: **{eff_name}** (gagal mengambil snapshot: `{probe_error}`)")
    elif xai.get("source_name") and xai.get("source_name") != "Belum dipilih":
        tech_lines.append(f"- Sumber pantauan: **{xai['source_name']}**")

    if analysis_mode == "snapshot" or (is_streaming and (wants_traffic or not (wants_model or wants_camera_list))):
        c = xai["counts_by_class"]
        th = xai["thresholds"]
        tech_lines.append(
            f"- Status & Skor: **{xai['status']}** (skor kepadatan **{xai['density_score']}**, kalibrasi `{xai.get('calibration_profile', 'default')}` — "
            f"Lancar `{th['lancar']}`, Padat `{th['padat']}`, Macet `{th['macet']}`)"
        )
        tech_lines.append(
            f"- Objek terdeteksi (per frame): **{xai['vehicle_count']} kendaraan** "
            f"({c['car']} mobil, {c['motorcycle']} motor, {c['bus']} bus, {c['truck']} truk), "
            f"{c['bicycle']} sepeda, {c['person']} orang"
        )
        tech_lines.append(
            "- Cara hitung: bus/truk ×2.5, mobil ×1.0, motor ×0.4, sepeda ×0.3, orang ×0.1 (+ faktor cuaca)."
        )
    if prediction and prediction.get("available"):
        tech_lines.append(
            f"- Prediksi 15–60 menit: **{prediction['predicted_status']}** "
            f"(proyeksi skor **{prediction['predicted_score']}**, tren **{prediction['trend']}**, "
            f"dari {prediction['samples']} pengamatan historis + BMKG)."
        )

    if weather and weather.get("available") and (wants_weather or matched_objects or wants_traffic or not (wants_model or wants_camera_list)):
        impact = weather.get("traffic_impact") or {}
        tech_lines.append(
            f"- Data BMKG ({weather['city']}, {weather.get('area_label', '')}): "
            f"{weather['weather_desc']}, {weather.get('temp_c')}°C, kelembapan {weather.get('humidity_pct')}%, "
            f"angin {weather.get('wind_kmh')} km/j ({weather.get('wind_dir')}), risiko cuaca: {impact.get('level')}."
        )
        if weather.get("forecast"):
            slots = [
                f"{f.get('local_datetime', '')[-8:-3]} ({f.get('weather_desc')}, {f.get('temp_c')}°C)"
                for f in weather["forecast"][:3]
            ]
            tech_lines.append(f"- Prakiraan singkat: {' → '.join(slots)}.")

    if tech_lines:
        sections.append("\n**Rincian Teknis & Data Pendukung**")
        sections.extend(tech_lines)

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
                "- Belum ada inferensi streaming berkelanjutan saat ini (deteksi on-demand tetap berjalan otomatis saat Anda menanyakan lokasi CCTV)."
            )

    if wants_camera_list:
        total = registry_summary.get("total_registered", 0)
        connected = registry_summary.get("connected_count", 0)
        cities = ", ".join(registry_summary.get("cities", [])[:6])
        sections.append("\n**Status Jaringan Kamera**")
        sections.append(
            f"- Total sumber terdaftar: **{total}** sumber (**{connected}** aktif/terhubung)."
        )
        if cities:
            sections.append(f"- Cakupan wilayah: {cities}.")

    return {
        "question": q,
        "answer": "\n".join(sections),
        "xai": xai,
        "weather": weather,
        "prediction": prediction,
        "llm_used": llm_model_used,
        "temporal_frames_count": len(temporal_frames_b64),
        "tracker_summary": tracker_summary,
        "snapshot_b64": snapshot_b64,
        "heatmap_b64": heatmap_b64,
        "navigation_actions": nav_actions,
        "probed_source": active_source_used,
        "matched_sources": matched_payload,
        "intent": {
            "traffic": wants_traffic,
            "weather": wants_weather,
            "model": wants_model,
            "camera_list": wants_camera_list,
            "matched_camera": bool(matched_objects),
        },
    }
