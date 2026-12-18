"""Extensible CCTV source registry backed by JSON storage."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Dict, List, Optional

from backend.app.models import (
    CCTVSource,
    CCTVSourceCreate,
    SourceStatusEnum,
    StreamResolutionType,
)
from backend.app.utils.logger import get_logger

logger = get_logger("source_registry")


def _slugify(text: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return slug or "cctv-source"


class SourceRegistry:
    """Loads, queries, updates, and persists public CCTV sources from sources.json."""

    def __init__(self, sources_file: Path | str) -> None:
        self.sources_file = Path(sources_file)
        self._sources: Dict[str, CCTVSource] = {}
        self.load()

    def load(self) -> None:
        """Load sources from JSON file into memory."""
        self._sources.clear()
        if not self.sources_file.exists():
            logger.warning("Sources file not found: %s", self.sources_file)
            return

        raw = json.loads(self.sources_file.read_text(encoding="utf-8"))
        for item in raw:
            src = CCTVSource(**item)
            self._sources[src.id] = src
        logger.info("Loaded %d CCTV sources from %s", len(self._sources), self.sources_file)

    def save(self) -> None:
        """Persist current static registry definitions to sources.json."""
        self.sources_file.parent.mkdir(parents=True, exist_ok=True)
        payload = []
        for src in self._sources.values():
            entry = {
                "id": src.id,
                "name": src.name,
                "city": src.city,
                "province": src.province,
                "category": src.category.value,
                "portal_url": src.portal_url,
                "latitude": src.latitude,
                "longitude": src.longitude,
                "adapter": src.adapter,
                "notes": src.notes,
                "extra_params": src.extra_params,
            }
            payload.append(entry)
        self.sources_file.write_text(
            json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8"
        )

    def list_all(self) -> List[CCTVSource]:
        return list(self._sources.values())

    def get(self, source_id: str) -> Optional[CCTVSource]:
        return self._sources.get(source_id)

    def query(
        self,
        province: Optional[str] = None,
        city: Optional[str] = None,
        category: Optional[str] = None,
        status: Optional[str] = None,
        search: Optional[str] = None,
    ) -> List[CCTVSource]:
        """Filter registered sources by province, city, category, status, or text."""
        results = self.list_all()
        if province:
            prov_l = province.strip().lower()
            results = [s for s in results if s.province.lower() == prov_l]
        if city:
            city_l = city.strip().lower()
            results = [s for s in results if s.city.lower() == city_l]
        if category:
            cat_l = category.strip().lower()
            results = [s for s in results if s.category.value.lower() == cat_l]
        if status:
            st_l = status.strip().lower()
            results = [s for s in results if s.status.value.lower() == st_l]
        if search:
            q = search.strip().lower()
            results = [
                s
                for s in results
                if q in s.name.lower()
                or q in s.city.lower()
                or q in s.province.lower()
                or q in s.portal_url.lower()
            ]
        return results

    def add_source(self, payload: CCTVSourceCreate, persist: bool = True) -> CCTVSource:
        """Add a new source without modifying Python code."""
        base_id = payload.id.strip() if payload.id else _slugify(f"{payload.city}-{payload.name}")
        candidate_id = base_id
        counter = 2
        while candidate_id in self._sources:
            candidate_id = f"{base_id}-{counter}"
            counter += 1

        src = CCTVSource(
            id=candidate_id,
            name=payload.name,
            city=payload.city,
            province=payload.province,
            category=payload.category,
            portal_url=payload.portal_url,
            latitude=payload.latitude,
            longitude=payload.longitude,
            adapter=payload.adapter,
            notes=payload.notes,
            extra_params=payload.extra_params,
        )
        self._sources[src.id] = src
        if persist:
            self.save()
        logger.info("Added new CCTV source '%s' (%s)", src.id, src.name)
        return src

    def update_runtime_status(
        self,
        source_id: str,
        status: SourceStatusEnum,
        resolution_type: Optional[StreamResolutionType] = None,
        resolved_stream_url: Optional[str] = None,
        last_checked_utc: Optional[str] = None,
        last_error: str = "",
    ) -> Optional[CCTVSource]:
        src = self._sources.get(source_id)
        if src is None:
            return None
        src.status = status
        if resolution_type is not None:
            src.resolution_type = resolution_type
        if resolved_stream_url is not None or resolution_type == StreamResolutionType.UNRESOLVED:
            src.resolved_stream_url = resolved_stream_url
        if last_checked_utc is not None:
            src.last_checked_utc = last_checked_utc
        src.last_error = last_error
        return src

    def summary(self) -> Dict[str, Any]:
        """Compute registry coverage & resolver success rate."""
        all_sources = self.list_all()
        total = len(all_sources)
        resolved = sum(
            1
            for s in all_sources
            if s.resolution_type is not None
            and s.resolution_type != StreamResolutionType.UNRESOLVED
        )
        connected = sum(1 for s in all_sources if s.status == SourceStatusEnum.CONNECTED)
        unresolved = sum(
            1
            for s in all_sources
            if s.status == SourceStatusEnum.UNRESOLVED
            or s.resolution_type == StreamResolutionType.UNRESOLVED
        )
        checked = sum(1 for s in all_sources if s.last_checked_utc is not None)
        success_rate = round((resolved / checked) * 100.0, 1) if checked > 0 else 0.0
        return {
            "total_registered": total,
            "checked_count": checked,
            "resolved_count": resolved,
            "connected_count": connected,
            "unresolved_count": unresolved,
            "resolver_success_rate_pct": success_rate,
            "provinces": sorted({s.province for s in all_sources}),
            "cities": sorted({s.city for s in all_sources}),
        }
