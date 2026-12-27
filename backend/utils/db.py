"""
utils/db.py

Connects the Flask backend to MongoDB (Atlas or local). If MongoDB is
unreachable (e.g. local dev without mongod installed), automatically falls
back to a persistent JSON-file-backed PyMongo-compatible store under
backend/.local_db/ so the full API works out of the box.
"""

from __future__ import annotations

import copy
import json
import os
import sys
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from bson import ObjectId
from pymongo import ASCENDING, DESCENDING, MongoClient
from pymongo.errors import DuplicateKeyError
from backend.config import Config


# ---------------------------------------------------------------------------
# Persistent local JSON fallback (used only when MongoDB is unreachable)
# ---------------------------------------------------------------------------

def _encode_value(val: Any) -> Any:
    if isinstance(val, ObjectId):
        return {"$oid": str(val)}
    if isinstance(val, datetime):
        return {"$date": val.isoformat()}
    if isinstance(val, dict):
        return {k: _encode_value(v) for k, v in val.items()}
    if isinstance(val, list):
        return [_encode_value(v) for v in val]
    return val


def _decode_value(val: Any) -> Any:
    if isinstance(val, dict):
        if set(val.keys()) == {"$oid"}:
            return ObjectId(val["$oid"])
        if set(val.keys()) == {"$date"}:
            dt = datetime.fromisoformat(val["$date"])
            return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
        return {k: _decode_value(v) for k, v in val.items()}
    if isinstance(val, list):
        return [_decode_value(v) for v in val]
    return val


def _matches_filter(doc: dict, query: Optional[dict]) -> bool:
    if not query:
        return True
    for key, expected in query.items():
        if key not in doc:
            return False
        actual = doc[key]
        if isinstance(expected, dict) and "$in" in expected:
            if actual not in expected["$in"]:
                return False
        elif actual != expected:
            return False
    return True


class _InsertOneResult:
    def __init__(self, inserted_id: ObjectId):
        self.inserted_id = inserted_id


class _UpdateResult:
    def __init__(self, matched_count: int, modified_count: int):
        self.matched_count = matched_count
        self.modified_count = modified_count


class _LocalCursor:
    def __init__(self, docs: List[dict]):
        self._docs = docs

    def sort(self, key: str, direction: int = ASCENDING) -> "_LocalCursor":
        reverse = direction == DESCENDING or direction == -1

        def _sort_key(doc: dict):
            v = doc.get(key)
            if isinstance(v, datetime):
                return (1, v.timestamp())
            if isinstance(v, (int, float)):
                return (1, v)
            if v is None:
                return (0, 0)
            return (1, str(v))

        self._docs.sort(key=_sort_key, reverse=reverse)
        return self

    def limit(self, n: int) -> "_LocalCursor":
        self._docs = self._docs[:n]
        return self

    def __iter__(self):
        return iter(self._docs)


class LocalCollection:
    """Thread-safe PyMongo-compatible collection backed by a JSON file."""

    def __init__(self, name: str, store_dir: Path) -> None:
        self.name = name
        self._path = store_dir / f"{name}.json"
        self._lock = threading.RLock()
        self._unique_fields: List[str] = []
        self._docs: List[dict] = self._load()

    def _load(self) -> List[dict]:
        if not self._path.exists():
            return []
        try:
            raw = json.loads(self._path.read_text(encoding="utf-8"))
            return [_decode_value(doc) for doc in raw]
        except (json.JSONDecodeError, OSError):
            return []

    def _save(self) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        encoded = [_encode_value(doc) for doc in self._docs]
        self._path.write_text(json.dumps(encoded, indent=2), encoding="utf-8")

    def create_index(self, keys: List[Tuple[str, int]], unique: bool = False, **kwargs) -> None:
        if unique:
            for field, _ in keys:
                if field not in self._unique_fields:
                    self._unique_fields.append(field)

    def find_one(self, query: Optional[dict] = None) -> Optional[dict]:
        with self._lock:
            for doc in self._docs:
                if _matches_filter(doc, query):
                    return copy.deepcopy(doc)
            return None

    def find(self, query: Optional[dict] = None) -> _LocalCursor:
        with self._lock:
            matched = [copy.deepcopy(doc) for doc in self._docs if _matches_filter(doc, query)]
            return _LocalCursor(matched)

    def insert_one(self, document: dict) -> _InsertOneResult:
        with self._lock:
            doc = copy.deepcopy(document)
            if "_id" not in doc:
                doc["_id"] = ObjectId()
            for field in self._unique_fields:
                if field in doc:
                    for existing in self._docs:
                        if existing.get(field) == doc[field]:
                            raise DuplicateKeyError(f"Duplicate value for unique field '{field}'")
            self._docs.append(doc)
            self._save()
            document["_id"] = doc["_id"]
            return _InsertOneResult(doc["_id"])

    def update_one(self, query: dict, update: dict) -> _UpdateResult:
        with self._lock:
            for doc in self._docs:
                if _matches_filter(doc, query):
                    if "$set" in update:
                        for k, v in update["$set"].items():
                            doc[k] = copy.deepcopy(v)
                    if "$inc" in update:
                        for k, v in update["$inc"].items():
                            doc[k] = (doc.get(k) or 0) + v
                    if "$push" in update:
                        for k, v in update["$push"].items():
                            arr = doc.setdefault(k, [])
                            arr.append(copy.deepcopy(v))
                    self._save()
                    return _UpdateResult(1, 1)
            return _UpdateResult(0, 0)

    def count_documents(self, query: Optional[dict] = None) -> int:
        with self._lock:
            return sum(1 for doc in self._docs if _matches_filter(doc, query))


class LocalDatabase:
    def __init__(self, db_name: str, store_dir: Path) -> None:
        self.name = db_name
        self._store_dir = store_dir / db_name
        self._store_dir.mkdir(parents=True, exist_ok=True)
        self._collections: Dict[str, LocalCollection] = {}

    def __getitem__(self, name: str) -> LocalCollection:
        if name not in self._collections:
            self._collections[name] = LocalCollection(name, self._store_dir)
        return self._collections[name]

    def list_collection_names(self) -> List[str]:
        return [p.stem for p in self._store_dir.glob("*.json")]


# ---------------------------------------------------------------------------
# Connect to MongoDB, or fall back cleanly to LocalDatabase
# ---------------------------------------------------------------------------

USING_LOCAL_DB = False
client = None

try:
    _mongo_client = MongoClient(Config.MONGODB_URI, serverSelectionTimeoutMS=2000)
    _mongo_client.admin.command("ping")
    client = _mongo_client
    db = client[Config.DB_NAME]
except Exception as e:
    USING_LOCAL_DB = True
    _local_dir = Path(__file__).resolve().parents[1] / ".local_db"
    print(f"MongoDB unreachable ({e}); using persistent local store at {_local_dir}")
    db = LocalDatabase(Config.DB_NAME, _local_dir)

companies_collection = db["companies"]      # one doc per registered company
jobs_collection = db["jobs"]                # one doc per job posting (Agent 1 output)
candidates_collection = db["candidates"]    # one doc per screened candidate (Agents 2-5 output)
pipeline_collection = db["pipeline"]        # audit log: which agent ran when
otp_collection = db["otps"]                 # short-lived OTPs for email verification

try:
    companies_collection.create_index([("email", ASCENDING)], unique=True)
    jobs_collection.create_index([("company_id", ASCENDING)])
    candidates_collection.create_index([("company_id", ASCENDING)])
    candidates_collection.create_index([("job_id", ASCENDING)])
    otp_collection.create_index([("expires_at", ASCENDING)], expireAfterSeconds=0)
except Exception as e:
    print(f"Warning: MongoDB index creation failed: {e}")


if __name__ == "__main__":
    mode = "Local JSON fallback" if USING_LOCAL_DB else "MongoDB"
    print(f"Database ready ({mode})!")
    print(f"   Database   : {Config.DB_NAME}")
    print(f"   Collections: {db.list_collection_names()}")
