"""
cache_utils.py
Simple, dependency-free file-based cache.

Each JD's raw text is hashed (SHA-256) and stored as its own JSON file.
This means:
  - Re-running the parser on the same JD costs zero API calls.
  - Cache entries are inspectable / debuggable individually (just JSON files).
  - No external cache service required -- works out of the box in VS Code.
"""

import hashlib
import json
from pathlib import Path
from typing import Any, Dict, Optional


class FileCache:
    def __init__(self, cache_dir: str):
        self.cache_dir = Path(cache_dir)
        self.cache_dir.mkdir(parents=True, exist_ok=True)

    @staticmethod
    def _key(text: str) -> str:
        return hashlib.sha256(text.strip().encode("utf-8")).hexdigest()

    def _path(self, key: str) -> Path:
        return self.cache_dir / f"{key}.json"

    def get(self, text: str) -> Optional[Dict[str, Any]]:
        path = self._path(self._key(text))
        if not path.exists():
            return None
        try:
            with open(path, "r", encoding="utf-8") as f:
                return json.load(f)
        except (json.JSONDecodeError, OSError):
            # Corrupt/partial cache entry -- treat as a miss rather than crash.
            return None

    def set(self, text: str, value: Dict[str, Any]) -> None:
        path = self._path(self._key(text))
        tmp_path = path.with_suffix(".tmp")
        with open(tmp_path, "w", encoding="utf-8") as f:
            json.dump(value, f, ensure_ascii=False, indent=2)
        tmp_path.replace(path)  # atomic on POSIX and Windows