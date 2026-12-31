"""Small, process-local district refresh for gaps between scheduled imports."""
from collections import OrderedDict
from copy import copy
from datetime import date
from threading import BoundedSemaphore, Lock
from time import monotonic

from app.services.agmarknet_fetcher import agmarknet_fetcher

_cache = OrderedDict()
_active = set()
_lock = Lock()
_slots = BoundedSemaphore(3)


def cached_records(district: str, state: str | None, day: date) -> list[dict]:
    """Read an already completed gap refresh without waiting on the provider."""
    key = (day, (state or "").strip().casefold(), district.strip().casefold())
    with _lock:
        expiry, rows = _cache.get(key, (0, []))
        return rows if expiry > monotonic() else []


def district_records(district: str, state: str | None, day: date) -> list[dict]:
    """Share the daily district feed across crops, including variety suffixes."""
    if not agmarknet_fetcher.is_configured():
        return []
    district = district.strip()
    state = (state or "").strip()
    key = (day, state.casefold(), district.casefold())
    with _lock:
        expiry, rows = _cache.get(key, (0, []))
        if expiry > monotonic():
            return rows
        if key in _active or not _slots.acquire(blocking=False):
            return []
        _active.add(key)
    records = []
    complete = False
    try:
        source = copy(agmarknet_fetcher)
        source.max_retries = 1
        source.timeout_seconds = 2.5
        deadline = monotonic() + 4
        for _ in range(3):
            if monotonic() >= deadline:
                break
            page = source.fetch_page(
                district=district, state=state or None, offset=len(records), limit=500,
            )
            if page["status"] != "ok":
                break
            records.extend(page["records"])
            if not page["has_more"] or not page["records"]:
                complete = True
                break
    finally:
        with _lock:
            _active.discard(key)
            _slots.release()
            _cache[key] = (monotonic() + (600 if records and complete else 60), records)
            _cache.move_to_end(key)
            while len(_cache) > 32:
                _cache.popitem(last=False)
    return records
