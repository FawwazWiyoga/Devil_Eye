"""Optional local Ollama LLM client for natural, grounded Explainable AI narratives.

Automatically detects whether Ollama is running locally (default: http://127.0.0.1:11434).
When unavailable, callers fall back cleanly to the deterministic grounded narrative engine
without breaking any feature or inventing data.
"""

from __future__ import annotations

import os
from typing import Any, Dict, List, Optional

import httpx

from backend.app.utils.logger import get_logger

logger = get_logger("ollama_client")

DEFAULT_OLLAMA_HOST = os.getenv("OLLAMA_HOST", "http://127.0.0.1:11434").rstrip("/")
DEFAULT_OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "")


class LocalOllamaClient:
    """Thin async wrapper around the local Ollama HTTP API."""

    def __init__(
        self,
        host: str = DEFAULT_OLLAMA_HOST,
        preferred_model: str = DEFAULT_OLLAMA_MODEL,
        timeout_sec: float = 18.0,
    ) -> None:
        self.host = host.rstrip("/")
        self.preferred_model = preferred_model.strip()
        self.timeout_sec = timeout_sec

    async def get_status(self) -> Dict[str, Any]:
        """Check whether local Ollama is reachable and list installed models."""
        try:
            async with httpx.AsyncClient(timeout=2.0) as client:
                r = await client.get(f"{self.host}/api/tags")
                r.raise_for_status()
                models_raw = r.json().get("models") or []
                names: List[str] = [str(m.get("name", "")) for m in models_raw if m.get("name")]
                selected = (
                    self.preferred_model
                    if self.preferred_model in names
                    else (names[0] if names else "")
                )
                return {
                    "available": bool(names),
                    "host": self.host,
                    "models": names,
                    "selected_model": selected,
                    "message": (
                        f"Ollama aktif ({selected})" if selected else "Ollama aktif, tetapi belum ada model diunduh."
                    ),
                }
        except Exception:
            return {
                "available": False,
                "host": self.host,
                "models": [],
                "selected_model": "",
                "message": "Ollama lokal tidak terdeteksi (mode narasi lokal aktif sebagai fallback).",
            }

    async def rewrite_human_narrative(
        self,
        *,
        question: str,
        facts_context: str,
        fallback_narrative: str,
    ) -> Dict[str, Any]:
        """Use local Ollama to write a warm, grounded explanation using ONLY real facts."""
        status = await self.get_status()
        if not status["available"] or not status["selected_model"]:
            return {"used_ollama": False, "model": "grounded-template", "text": fallback_narrative}

        model_name = status["selected_model"]
        system_prompt = (
            "Kamu adalah asisten pemantau lalu lintas Sumatera Barat yang ramah, hangat, "
            "dan berbicara layaknya warga lokal yang sedang melihat langsung kamera CCTV. "
            "Aturan ketat:\n"
            "1. Jawab HANYA dalam bahasa Indonesia natural (2–4 kalimat singkat, hangat, tidak kaku).\n"
            "2. JANGAN mengarang angka, nama jalan, atau kondisi cuaca di luar DATA FAKTA.\n"
            "3. Jangan gunakan istilah kaku seperti 'skor kepadatan berbobot' atau 'objek target' di paragraf utama.\n"
            "4. Jika diprediksi hujan, berikan saran singkat yang ramah."
        )
        user_prompt = f"Pertanyaan pengguna: {question}\n\nDATA FAKTA:\n{facts_context}"

        payload = {
            "model": model_name,
            "stream": False,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "options": {"temperature": 0.4},
        }
        try:
            async with httpx.AsyncClient(timeout=self.timeout_sec) as client:
                resp = await client.post(f"{self.host}/api/chat", json=payload)
                resp.raise_for_status()
                msg = (resp.json().get("message") or {}).get("content", "").strip()
                if msg:
                    return {
                        "used_ollama": True,
                        "model": f"ollama:{model_name}",
                        "text": msg,
                    }
        except Exception as exc:
            logger.warning("Ollama chat failed, using fallback template: %s", exc)

        return {"used_ollama": False, "model": "grounded-template", "text": fallback_narrative}
