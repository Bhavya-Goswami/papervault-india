"""Simple in-process TTL cache for discovery/search results."""
from __future__ import annotations

import time


class TTLCache:
    def __init__(self, ttl_seconds: int = 3600):
        self.ttl = ttl_seconds
        self._store: dict[str, tuple[float, object]] = {}

    def get(self, key: str):
        item = self._store.get(key)
        if item is None:
            return None
        expires, value = item
        if time.monotonic() > expires:
            del self._store[key]
            return None
        return value

    def set(self, key: str, value):
        self._store[key] = (time.monotonic() + self.ttl, value)

    def clear(self):
        self._store.clear()
