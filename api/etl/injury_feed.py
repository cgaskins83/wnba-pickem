"""
ESPN WNBA injury feed — cached 1 hour in-process.
Single source of truth for injury status across routes and ETL.
"""
import time
import unicodedata
import httpx

_ESPN_URL = "https://site.api.espn.com/apis/site/v2/sports/basketball/wnba/injuries"
_CACHE: dict = {}          # {"data": dict, "ts": float}
_CACHE_TTL  = 3600         # 1 hour

RISKY_STATUSES   = {"out", "doubtful"}
CAUTION_STATUSES = {"questionable", "day-to-day", "probable"}


def normalize_name(name: str) -> str:
    """Strip accents, lowercase, remove Jr./II/III/IV suffixes."""
    name = "".join(
        c for c in unicodedata.normalize("NFD", name)
        if unicodedata.category(c) != "Mn"
    )
    for suffix in (" jr.", " jr", " ii", " iii", " iv"):
        if name.lower().endswith(suffix):
            name = name[: -len(suffix)]
    return name.strip().lower()


def get_injury_map() -> dict:
    """
    Returns {normalized_player_name: {"status": str, "detail": str}}.
    Fetches from ESPN once per hour; returns cached data on subsequent calls.
    """
    now = time.time()
    if _CACHE.get("ts") and (now - _CACHE["ts"]) < _CACHE_TTL:
        return _CACHE["data"]

    result = {}
    try:
        r = httpx.get(_ESPN_URL, timeout=10)
        r.raise_for_status()
        raw = r.json()
        for team_entry in raw.get("injuries", []):
            for injury in team_entry.get("injuries", []):
                athlete = injury.get("athlete", {})
                name = athlete.get("displayName") or athlete.get("fullName") or ""
                if not name:
                    continue
                status = injury.get("status", "")
                detail = (
                    injury.get("shortComment")
                    or injury.get("longComment")
                    or injury.get("type", {}).get("description", "")
                    or ""
                )
                result[normalize_name(name)] = {"status": status, "detail": detail}
    except Exception:
        pass  # return stale cache or empty on network failure

    _CACHE["data"] = result
    _CACHE["ts"]   = now
    return result


def get_injury_status(player_name: str) -> dict | None:
    """Returns {"status": str, "detail": str} or None if not on injury report."""
    return get_injury_map().get(normalize_name(player_name))


def is_risky(player_name: str) -> bool:
    """True if player is Out or Doubtful — hard block on predictions."""
    info = get_injury_status(player_name)
    return bool(info and info["status"].lower() in RISKY_STATUSES)


def injury_badge(player_name: str) -> str:
    """Short display string: '🏥 Out', '⚠️ Questionable', or '' if healthy."""
    info = get_injury_status(player_name)
    if not info:
        return ""
    sl = info["status"].lower()
    if sl in RISKY_STATUSES:
        return f"🏥 {info['status']}"
    if sl in CAUTION_STATUSES:
        return f"⚠️ {info['status']}"
    return info["status"]
