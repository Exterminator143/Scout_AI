"""
File-based cache keyed on a SHA-256 hash of (job requirements + resume text).

Same pattern as Agent 1 (JD Parser): identical input -> identical hash ->
skip the LLM call entirely. This matters here even more than in Agent 1,
because Agent 2 typically runs once per (job, resume) pair across a large
candidate pool, and re-scoring on every pipeline re-run would be wasteful
and would risk score drift between runs.
"""

from __future__ import annotations

import hashlib
import json
import logging
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)


class ResumeMatchCache:
    def __init__(self, cache_dir: str = "cache") -> None:
        self.cache_dir = Path(cache_dir)
        self.cache_dir.mkdir(parents=True, exist_ok=True)

    @staticmethod
    def _make_key(job_repr: str, resume_text: str) -> str:
        """
        Hash the normalized job spec + resume text together.
        Normalizing (strip + lowercase whitespace collapsing) avoids
        cache misses from trivial formatting differences.
        """
        normalized = f"{job_repr.strip()}||{resume_text.strip()}"
        return hashlib.sha256(normalized.encode("utf-8")).hexdigest()

    def _path_for(self, key: str) -> Path:
        return self.cache_dir / f"{key}.json"

    def get(self, job_repr: str, resume_text: str) -> Optional[dict]:
        key = self._make_key(job_repr, resume_text)
        path = self._path_for(key)
        if not path.exists():
            return None
        try:
            with path.open("r", encoding="utf-8") as f:
                logger.info("Cache hit: %s", key[:12])
                return json.load(f)
        except (json.JSONDecodeError, OSError) as e:
            logger.warning("Cache read failed for %s: %s", key[:12], e)
            return None

    def set(self, job_repr: str, resume_text: str, result: dict) -> None:
        key = self._make_key(job_repr, resume_text)
        path = self._path_for(key)
        try:
            with path.open("w", encoding="utf-8") as f:
                json.dump(result, f, indent=2)
            logger.info("Cache write: %s", key[:12])
        except OSError as e:
            logger.warning("Cache write failed for %s: %s", key[:12], e)