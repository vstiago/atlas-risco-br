"""Local TTL JSON cache for Layer B live feeds with graceful offline fallback."""

from __future__ import annotations

import json
import os
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any


def get_live_cache_dir() -> Path:
    env_dir = os.environ.get("ATLAS_RISCO_CACHE_DIR")
    if env_dir:
        d = Path(env_dir)
    else:
        d = Path.home() / ".cache" / "atlas-risco-br" / "live"
    d.mkdir(parents=True, exist_ok=True)
    return d


def list_live_cache_files() -> list[str]:
    d = get_live_cache_dir()
    if not d.exists():
        return []
    return sorted(p.name for p in d.glob("*.json"))


def read_cached_json(key: str) -> dict[str, Any] | None:
    p = get_live_cache_dir() / f"{key}.json"
    if not p.exists():
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return None


def write_cached_json(key: str, payload: Any) -> None:
    p = get_live_cache_dir() / f"{key}.json"
    envelope = {
        "cached_at_epoch": time.time(),
        "payload": payload,
    }
    p.write_text(json.dumps(envelope, ensure_ascii=False), encoding="utf-8")


def fetch_with_ttl_cache(
    key: str,
    fetcher: Callable[[], Any],
    *,
    ttl_seconds: int = 900,
    offline: bool = False,
) -> tuple[Any | None, str]:
    """Return (payload, cache_state) with TTL reuse and offline fallback."""
    cached = read_cached_json(key)
    now = time.time()

    if cached is not None:
        age = now - float(cached.get("cached_at_epoch", 0.0))
        if offline:
            return cached.get("payload"), "cached_fallback"
        if age <= ttl_seconds:
            return cached.get("payload"), "live_fresh"

    if offline:
        return None, "unavailable_offline"

    try:
        fresh = fetcher()
        write_cached_json(key, fresh)
        return fresh, "live_fresh"
    except Exception:
        if cached is not None:
            return cached.get("payload"), "cached_fallback"
        return None, "unavailable_offline"
