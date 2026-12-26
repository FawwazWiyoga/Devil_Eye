"""Lightweight offloaded Qwen3-VL-8B-Instruct engine with multi-frame temporal VQA.

Keeps the FastAPI backend ultra-light (zero local 8B PyTorch weights in process RAM):
- Primary: Local Ollama (`http://127.0.0.1:11434`, model `qwen3-vl:8b-instruct` / `qwen3-vl:8b`)
- Optional: OpenAI-compatible remote VLM server (`VLM_API_BASE`, `VLM_API_KEY`, model `Qwen/Qwen3-VL-8B-Instruct`)
- Honest Fallback: Deterministic YOLO + Tracker + BMKG grounded analysis when VLM is offline.

Lightweight optimizations:
- Compact keyframe resizing (max_width=512, JPEG q=68) before base64 encoding
- Evenly spaced multi-frame temporal sampling (default 3 frames) for activity/motion understanding
- Bounded sliding-window session memory (`max_turns=8`) for context retention
- Short-TTL cache for identical recent visual queries
"""

from __future__ import annotations

import base64
import hashlib
import os
import time
from collections import OrderedDict
from typing import Any, Dict, List, Optional, Tuple

import cv2
import httpx
import numpy as np

from backend.app.utils.logger import get_logger

logger = get_logger("vlm_engine")

DEFAULT_VLM_MODEL = os.getenv("VLM_MODEL", "Qwen3-VL-8B-Instruct")
DEFAULT_OLLAMA_HOST = os.getenv("OLLAMA_HOST", "http://127.0.0.1:11434").rstrip("/")
DEFAULT_OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "qwen3-vl:8b")
DEFAULT_VLM_API_BASE = os.getenv("VLM_API_BASE", "").rstrip("/")
DEFAULT_VLM_API_KEY = os.getenv("VLM_API_KEY", "")

MAX_FRAME_WIDTH = int(os.getenv("VLM_MAX_FRAME_WIDTH", "512"))
JPEG_QUALITY = int(os.getenv("VLM_JPEG_QUALITY", "68"))
MAX_TEMPORAL_FRAMES = int(os.getenv("VLM_MAX_FRAMES", "3"))
CACHE_TTL_SEC = float(os.getenv("VLM_CACHE_TTL_SEC", "15.0"))


def encode_compact_frame(
    frame_bgr: np.ndarray,
    max_width: int = MAX_FRAME_WIDTH,
    jpeg_quality: int = JPEG_QUALITY,
) -> Optional[str]:
    """Resize and JPEG-encode a frame to a compact base64 string (no data URI prefix)."""
    if frame_bgr is None or frame_bgr.size == 0:
        return None
    h, w = frame_bgr.shape[:2]
    target = frame_bgr
    if w > max_width:
        scale = float(max_width) / float(w)
        target = cv2.resize(
            frame_bgr,
            (max_width, max(1, int(round(h * scale)))),
            interpolation=cv2.INTER_AREA,
        )
    ok, buf = cv2.imencode(".jpg", target, [int(cv2.IMWRITE_JPEG_QUALITY), jpeg_quality])
    if not ok:
        return None
    return base64.b64encode(buf.tobytes()).decode("ascii")


def sample_temporal_frames(
    frames: List[np.ndarray], max_frames: int = MAX_TEMPORAL_FRAMES
) -> List[np.ndarray]:
    """Pick evenly spaced keyframes across a captured burst for temporal understanding."""
    valid = [f for f in frames if f is not None and f.size > 0]
    if not valid:
        return []
    if len(valid) <= max_frames:
        return valid
    if max_frames <= 1:
        return [valid[-1]]
    indices = [
        int(round(i * (len(valid) - 1) / (max_frames - 1))) for i in range(max_frames)
    ]
    seen = set()
    chosen: List[np.ndarray] = []
    for idx in indices:
        if idx not in seen:
            seen.add(idx)
            chosen.append(valid[idx])
    return chosen


class SessionMemory:
    """Bounded per-session multi-turn context retention store."""

    def __init__(self, max_sessions: int = 32, max_turns: int = 8) -> None:
        self.max_sessions = max_sessions
        self.max_turns = max_turns
        self._sessions: "OrderedDict[str, List[Dict[str, str]]]" = OrderedDict()

    def get_history(self, session_id: str) -> List[Dict[str, str]]:
        sid = (session_id or "default").strip() or "default"
        if sid not in self._sessions:
            return []
        self._sessions.move_to_end(sid)
        return list(self._sessions[sid])

    def append(self, session_id: str, role: str, content: str) -> None:
        sid = (session_id or "default").strip() or "default"
        if sid not in self._sessions:
            if len(self._sessions) >= self.max_sessions:
                self._sessions.popitem(last=False)
            self._sessions[sid] = []
        msgs = self._sessions[sid]
        # Keep stored content compact so context windows stay fast & lightweight
        trimmed = content.strip()
        if len(trimmed) > 700:
            trimmed = trimmed[:700] + "..."
        msgs.append({"role": role, "content": trimmed})
        max_msgs = self.max_turns * 2
        if len(msgs) > max_msgs:
            del msgs[:-max_msgs]
        self._sessions.move_to_end(sid)

    def clear(self, session_id: str = "default") -> None:
        self._sessions.pop((session_id or "default").strip() or "default", None)


class Qwen3VLEngine:
    """Offloaded VLM engine targeting Qwen3-VL-8B-Instruct via Ollama or OpenAI-compatible API."""

    CAPABILITIES = [
        "object_understanding",
        "activity_understanding",
        "temporal_understanding",
        "visual_question_answering",
        "context_retention",
        "real_time_practicality",
    ]

    def __init__(
        self,
        model_name: str = DEFAULT_VLM_MODEL,
        ollama_host: str = DEFAULT_OLLAMA_HOST,
        ollama_model: str = DEFAULT_OLLAMA_MODEL,
        api_base: str = DEFAULT_VLM_API_BASE,
        api_key: str = DEFAULT_VLM_API_KEY,
        timeout_sec: float = 28.0,
    ) -> None:
        self.model_name = model_name
        self.ollama_host = ollama_host.rstrip("/")
        self.ollama_model = ollama_model.strip()
        self.api_base = api_base.rstrip("/")
        self.api_key = api_key.strip()
        self.timeout_sec = timeout_sec

        self.memory = SessionMemory(max_sessions=32, max_turns=8)
        self._cache: Dict[str, Tuple[float, Dict[str, Any]]] = {}

    def _build_system_prompt(self) -> str:
        return (
            "Kamu adalah analis lalu lintas visual berbasis Qwen3-VL-8B-Instruct untuk CCTV publik. "
            "Kamu menerima 1–3 frame berurutan (urutan waktu t1 → t2 → t3) beserta data telemetri nyata "
            "(deteksi YOLO, tracking kecepatan, dan cuaca BMKG).\n"
            "Tugas utamamu:\n"
            "1. Object understanding: sebutkan kendaraan/orang/objek yang benar-benar terlihat.\n"
            "2. Activity & temporal understanding: bandingkan perubahan posisi antar frame untuk "
            "menjelaskan apakah arus sedang bergerak lancar, melambat, berhenti/macet, atau ada aktivitas khusus.\n"
            "3. Visual Question Answering: jawab pertanyaan pengguna secara langsung, hangat, alami, dan ramah manusia "
            "dalam bahasa Indonesia (2–4 kalimat padat).\n"
            "4. Context retention: manfaatkan riwayat percakapan sebelumnya jika relevan.\n"
            "5. Kejujuran ketat: JANGAN mengarang objek, angka, atau kejadian yang tidak ada di gambar/data fakta."
        )

    async def get_status(self) -> Dict[str, Any]:
        """Check whether remote OpenAI-compatible VLM or local Ollama is live."""
        # 1. Check optional remote GPU OpenAI-compatible endpoint
        if self.api_base:
            try:
                headers = {"Authorization": f"Bearer {self.api_key}"} if self.api_key else {}
                async with httpx.AsyncClient(timeout=2.5) as client:
                    r = await client.get(f"{self.api_base}/models", headers=headers)
                    if r.status_code < 400:
                        return {
                            "available": True,
                            "provider": "openai_compatible",
                            "endpoint": self.api_base,
                            "target_model": self.model_name,
                            "selected_model": self.model_name,
                            "capabilities": self.CAPABILITIES,
                            "optimization": {
                                "max_frame_width": MAX_FRAME_WIDTH,
                                "jpeg_quality": JPEG_QUALITY,
                                "max_temporal_frames": MAX_TEMPORAL_FRAMES,
                                "offloaded_inference": True,
                            },
                            "message": f"Remote VLM aktif ({self.model_name})",
                        }
            except Exception as exc:
                logger.debug("Remote VLM check failed: %s", exc)

        # 2. Check local Ollama (prefers qwen3-vl / vl models)
        try:
            async with httpx.AsyncClient(timeout=2.0) as client:
                r = await client.get(f"{self.ollama_host}/api/tags")
                r.raise_for_status()
                names = [str(m.get("name", "")) for m in (r.json().get("models") or []) if m.get("name")]
                preferred_matches = [
                    n for n in names
                    if "qwen3-vl" in n.lower() or "qwen2.5vl" in n.lower() or "vl" in n.lower()
                ]
                selected = (
                    self.ollama_model
                    if self.ollama_model in names
                    else (preferred_matches[0] if preferred_matches else (names[0] if names else ""))
                )
                return {
                    "available": bool(selected),
                    "provider": "ollama",
                    "endpoint": self.ollama_host,
                    "target_model": self.model_name,
                    "selected_model": selected,
                    "models": names,
                    "capabilities": self.CAPABILITIES,
                    "optimization": {
                        "max_frame_width": MAX_FRAME_WIDTH,
                        "jpeg_quality": JPEG_QUALITY,
                        "max_temporal_frames": MAX_TEMPORAL_FRAMES,
                        "offloaded_inference": True,
                    },
                    "message": (
                        f"Ollama aktif ({selected})"
                        if selected
                        else "Ollama aktif, tetapi model qwen3-vl:8b belum diunduh."
                    ),
                }
        except Exception:
            return {
                "available": False,
                "provider": "fallback_grounded",
                "endpoint": self.ollama_host,
                "target_model": self.model_name,
                "selected_model": "",
                "models": [],
                "capabilities": self.CAPABILITIES,
                "optimization": {
                    "max_frame_width": MAX_FRAME_WIDTH,
                    "jpeg_quality": JPEG_QUALITY,
                    "max_temporal_frames": MAX_TEMPORAL_FRAMES,
                    "offloaded_inference": True,
                },
                "message": (
                    f"Target model {self.model_name} belum terhubung (Ollama/VLM server offline). "
                    "Menggunakan fallback analisis YOLO + Tracker + BMKG yang ringan."
                ),
            }

    async def analyze_with_vlm(
        self,
        *,
        question: str,
        facts_context: str,
        fallback_narrative: str,
        frames_b64: Optional[List[str]] = None,
        session_id: str = "default",
    ) -> Dict[str, Any]:
        """Run multi-frame VQA via offloaded Qwen3-VL-8B-Instruct with session memory & cache."""
        images = [b for b in (frames_b64 or []) if b]

        # Short-TTL cache for identical recent queries
        cache_key = hashlib.sha256(
            f"{session_id}|{question.strip().lower()}|{facts_context}|{len(images)}".encode("utf-8")
        ).hexdigest()
        now = time.monotonic()
        cached = self._cache.get(cache_key)
        if cached and (now - cached[0] < CACHE_TTL_SEC):
            return {**cached[1], "cached": True}

        status = await self.get_status()
        history = self.memory.get_history(session_id)
        system_prompt = self._build_system_prompt()
        user_text = (
            f"Pertanyaan: {question}\n\n"
            f"Jumlah frame berurutan terlampir: {len(images)}\n"
            f"DATA TELEMETRI NYATA:\n{facts_context}"
        )

        result: Optional[Dict[str, Any]] = None

        # Path A: Remote OpenAI-compatible VLM server (vLLM / LM Studio / SGLang)
        if status["available"] and status["provider"] == "openai_compatible":
            content_parts: List[Dict[str, Any]] = [{"type": "text", "text": user_text}]
            for img_b64 in images:
                content_parts.append(
                    {
                        "type": "image_url",
                        "image_url": {"url": f"data:image/jpeg;base64,{img_b64}"},
                    }
                )
            messages: List[Dict[str, Any]] = [{"role": "system", "content": system_prompt}]
            messages.extend(history)
            messages.append({"role": "user", "content": content_parts})
            headers = {"Authorization": f"Bearer {self.api_key}"} if self.api_key else {}
            try:
                async with httpx.AsyncClient(timeout=self.timeout_sec) as client:
                    resp = await client.post(
                        f"{self.api_base}/chat/completions",
                        headers=headers,
                        json={
                            "model": self.model_name,
                            "messages": messages,
                            "temperature": 0.35,
                            "max_tokens": 380,
                        },
                    )
                    resp.raise_for_status()
                    text = resp.json()["choices"][0]["message"]["content"].strip()
                    if text:
                        result = {
                            "used_vlm": True,
                            "provider": "openai_compatible",
                            "model": self.model_name,
                            "temporal_frames": len(images),
                            "text": text,
                        }
            except Exception as exc:
                logger.warning("Remote Qwen3-VL call failed, falling back: %s", exc)

        # Path B: Local Ollama VLM
        elif status["available"] and status["provider"] == "ollama":
            ollama_model = status["selected_model"]
            messages = [{"role": "system", "content": system_prompt}]
            messages.extend(history)
            user_msg: Dict[str, Any] = {"role": "user", "content": user_text}
            if images:
                user_msg["images"] = images
            messages.append(user_msg)
            try:
                async with httpx.AsyncClient(timeout=self.timeout_sec) as client:
                    resp = await client.post(
                        f"{self.ollama_host}/api/chat",
                        json={
                            "model": ollama_model,
                            "stream": False,
                            "messages": messages,
                            "options": {"temperature": 0.35, "num_predict": 380},
                        },
                    )
                    resp.raise_for_status()
                    text = (resp.json().get("message") or {}).get("content", "").strip()
                    if text:
                        result = {
                            "used_vlm": True,
                            "provider": "ollama",
                            "model": f"ollama:{ollama_model}",
                            "temporal_frames": len(images),
                            "text": text,
                        }
            except Exception as exc:
                logger.warning("Ollama Qwen3-VL call failed, falling back: %s", exc)

        if result is None:
            result = {
                "used_vlm": False,
                "provider": "fallback_grounded",
                "model": f"fallback ({self.model_name} offline)",
                "temporal_frames": len(images),
                "text": fallback_narrative,
            }

        # Retain concise multi-turn memory for context retention
        self.memory.append(session_id, "user", question)
        self.memory.append(session_id, "assistant", result["text"])

        # Bound cache size to keep memory footprint tiny
        if len(self._cache) >= 64:
            self._cache.clear()
        self._cache[cache_key] = (now, result)
        return result
