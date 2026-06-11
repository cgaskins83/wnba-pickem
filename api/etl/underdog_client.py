"""
Underdog Fantasy lines pull — SQLite version.

Auth: auto-login with stored email/password, or manual Bearer token fallback.

Workflow:
  1. Store email + password once in Settings  (POST /api/underdog/credentials)
  2. App logs in automatically on every fetch → fresh token, no manual step
  3. Fallback: paste Bearer token manually if auto-login is unavailable
"""
import json
import logging
import httpx
from datetime import datetime
from rapidfuzz import process, fuzz
from db import get_conn
from etl.injury_feed import normalize_name, is_risky

logger = logging.getLogger(__name__)

UD_BASE    = "https://api.underdogfantasy.com"
# Auth0 Resource Owner Password grant (derived from JWT iss/azp/aud fields)
UD_AUTH    = "https://login.underdogsports.com/oauth/token"
UD_AUD     = "https://api.underdogfantasy.com"
UD_CLIENT  = "cQvYz1T2BAFbix4dYR37dyD9O0Thf1s6"

# Underdog stat_value key → internal stat code
# These are the `over_under` field values returned by Underdog
STAT_MAP = {
    "points":                          "PTS",
    "rebounds":                        "REB",
    "assists":                         "AST",
    "pts_rebs_asts":                   "PRA",
    "steals":                          "STL",
    "blocks":                          "BLK",
    "three_point_field_goals_made":    "3PM",
    "pts_rebs":                        "PR",
    "pts_asts":                        "PA",
    # alternate spellings seen in the wild
    "pts+rebs+asts":                   "PRA",
    "pts+rebs":                        "PR",
    "pts+asts":                        "PA",
    "3-pt made":                       "3PM",
    "3pt made":                        "3PM",
}

TIER_THRESHOLDS = [
    ("A",    9.0),
    ("B",    5.0),
    ("C",    3.0),
    ("NONE", 0.0),
]

# Stable device ID (matches what browsers send; not sensitive)
_DEVICE_ID = "1d260ae6-1120-4dc6-9b11-2f58f5348717"


def _upsert_status(key: str, value: str):
    with get_conn() as conn:
        conn.execute("""
            INSERT INTO system_status (key, value, updated_at)
            VALUES (?, ?, datetime('now'))
            ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at
        """, (key, value))


def _get_stored(key: str) -> str:
    with get_conn() as conn:
        cur = conn.execute("SELECT value FROM system_status WHERE key = ?", (key,))
        row = cur.fetchone()
    return (row["value"] or "").strip() if row else ""


def _strip_bearer(token: str) -> str:
    token = token.strip()
    for prefix in ("authorization: bearer ", "authorization:bearer ", "bearer "):
        if token.lower().startswith(prefix):
            token = token[len(prefix):].strip()
    return token


def login_and_get_token() -> str:
    """
    Log in with stored email/password and return a fresh Bearer token.
    Returns "" if credentials are missing or login fails.
    """
    email    = _get_stored("underdog_email")
    password = _get_stored("underdog_password")
    if not email or not password:
        return ""

    try:
        r = httpx.post(
            UD_AUTH,
            json={
                "grant_type": "password",
                "username":   email,
                "password":   password,
                "audience":   UD_AUD,
                "client_id":  UD_CLIENT,
                "scope":      "offline_access",
            },
            headers={
                "User-Agent":   "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36",
                "Accept":       "application/json",
                "Content-Type": "application/json",
            },
            timeout=15,
        )
        if r.status_code == 200:
            data  = r.json()
            token = data.get("access_token") or data.get("token") or ""
            if token:
                _upsert_status("underdog_token", token)
                _upsert_status("underdog_token_updated_at", datetime.utcnow().isoformat())
                logger.info("Underdog auto-login successful")
                return token
        logger.warning(f"Underdog login failed: {r.status_code} {r.text[:200]}")
    except Exception as e:
        logger.warning(f"Underdog login error: {e}")
    return ""


def get_token() -> str:
    """
    Return a valid Bearer token.
    Priority: auto-login (if credentials stored) → manual token fallback.
    """
    # Try auto-login first
    token = login_and_get_token()
    if token:
        return token

    # Fall back to manually stored token
    token = _get_stored("underdog_token")
    return _strip_bearer(token)


def fetch_lines() -> dict:
    token = get_token()
    if not token:
        logger.error("Underdog token not available — set credentials or paste token in Settings")
        _upsert_status("underdog_cookie_status", "missing")
        return {}

    headers = {
        "User-Agent":       "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/147.0.0.0 Safari/537.36",
        "Accept":           "application/json",
        "Authorization":    f"Bearer {token}",
        "client-device-id": _DEVICE_ID,
        "Origin":           "https://underdogfantasy.com",
        "Referer":          "https://underdogfantasy.com/",
    }

    r = httpx.get(
        f"{UD_BASE}/v1/lobbies/content/lines",
        params={
            "include_live":              "true",
            "product":                   "fantasy",
            "product_experience_id":     "018e1234-5678-9abc-def0-123456789006",
            "show_mass_option_markets":  "false",
            "sport_id":                  "WNBA",
            "state_config_id":           "725014ef-3570-4e93-871d-d69674ab3521",
        },
        headers=headers,
        timeout=30,
    )

    if r.status_code in (401, 403):
        logger.error("Underdog token expired or invalid")
        _upsert_status("underdog_cookie_status", "expired")
        return {}

    r.raise_for_status()

    result = r.json()
    if not isinstance(result, dict):
        logger.error(f"Underdog API returned unexpected type {type(result).__name__}: {str(result)[:200]}")
        return {}

    _upsert_status("underdog_cookie_status", "active")
    _upsert_status("last_ud_fetch", datetime.utcnow().isoformat())
    return result


def parse_and_store_lines(data: dict) -> list:
    """
    Parse Underdog response and store to underdog_lines table.
    Returns list of dicts for compute_edges.

    Response shape:
      data["over_under_lines"]  — list of line objects
      data["players"]           — dict keyed by player id
      data["appearances"]       — dict keyed by appearance id (links line → player + game_time)
      data["games"]             — dict keyed by game id
    """
    if not data:
        return []

    lines      = data.get("over_under_lines", [])
    players_d  = data.get("players", {})
    appear_d   = data.get("appearances", {}) or {}
    games_d    = data.get("games", {}) or {}

    # Normalize: some responses use lists instead of dicts
    if isinstance(players_d, list):
        players_d = {str(p["id"]): p for p in players_d}
    if isinstance(appear_d, list):
        appear_d = {str(a["id"]): a for a in appear_d}
    if isinstance(games_d, list):
        games_d = {str(g["id"]): g for g in games_d}

    # Load DB players
    with get_conn() as conn:
        cur = conn.cursor()
        cur.execute("SELECT id, name FROM players WHERE status = 'ACTIVE' OR status IS NULL")
        db_players   = {r["name"]: r["id"] for r in cur.fetchall()}
    player_names = list(db_players.keys())

    stored = []

    for line in lines:
        # Stat type
        stat_raw  = (line.get("over_under") or line.get("stat_value") or "").lower().strip()
        stat_type = STAT_MAP.get(stat_raw)
        if not stat_type:
            continue

        line_score = line.get("stat_value") if isinstance(line.get("stat_value"), (int, float)) else None
        # Underdog sometimes uses "line" key
        if line_score is None:
            line_score = line.get("line") or line.get("option_value")
        if line_score is None:
            continue
        line_score = float(line_score)

        # Resolve player via appearance
        appearance_id = str(line.get("appearance_id") or "")
        appearance    = appear_d.get(appearance_id, {})
        ud_player_id  = str(appearance.get("player_id") or line.get("player_id") or "")
        ud_player     = players_d.get(ud_player_id, {})
        ud_name       = ud_player.get("name") or ud_player.get("display_name") or ""

        if not ud_name or not player_names:
            continue

        # Fuzzy match
        norm_ud   = normalize_name(ud_name)
        norm_names = {normalize_name(n): n for n in player_names}
        match = process.extractOne(norm_ud, list(norm_names.keys()), scorer=fuzz.token_set_ratio)
        if not match or match[1] < 88:
            logger.debug(f"No match for Underdog player '{ud_name}' (best={match})")
            continue

        db_player_name = norm_names[match[0]]
        player_id      = db_players[db_player_name]

        if is_risky(ud_name):
            logger.info(f"Skipping {ud_name} — injury status risky")
            continue

        # Game time from game or appearance
        game_time = None
        game_id_ud = str(appearance.get("match_id") or appearance.get("game_id") or line.get("match_id") or "")
        game_obj   = games_d.get(game_id_ud, {})
        raw_ts     = (game_obj.get("scheduled_at") or game_obj.get("start_time")
                      or appearance.get("scheduled_at") or line.get("scheduled_at"))
        if raw_ts:
            try:
                game_time = datetime.fromisoformat(raw_ts.replace("Z", "+00:00")).isoformat()
            except Exception:
                pass

        with get_conn() as conn:
            cur = conn.execute("""
                INSERT INTO underdog_lines
                  (player_id, underdog_player_id, stat_type, line_score, game_time, raw_json)
                VALUES (?, ?, ?, ?, ?, ?)
            """, (player_id, ud_player_id, stat_type, line_score, game_time, json.dumps(line)))
            line_id = cur.lastrowid

        stored.append({
            "line_id":   line_id,
            "player_id": player_id,
            "stat_type": stat_type,
            "line":      line_score,
            "game_time": game_time,
            "odds_type": "standard",   # Underdog has no direction restriction
        })

    logger.info(f"Stored {len(stored)} Underdog lines")
    return stored


def compute_edges(stored_lines: list):
    from ml.predictor import predict_single

    for item in stored_lines:
        game_id = None
        with get_conn() as conn:
            if item["game_time"]:
                row = conn.execute("""
                    SELECT g.id FROM games g
                    JOIN players p ON p.team_id IN (g.home_team_id, g.away_team_id)
                    WHERE p.id = ?
                      AND date(g.game_time) = date(?)
                      AND strftime('%Y', g.game_time) = strftime('%Y', ?)
                    LIMIT 1
                """, (item["player_id"], item["game_time"], item["game_time"])).fetchone()
                game_id = row["id"] if row else None

        if not game_id:
            logger.debug(f"No DB game for UD player {item['player_id']} at {item['game_time']} — storing edge without game_id")

        try:
            pred = predict_single(
                player_id = item["player_id"],
                game_id   = game_id,
                stat_type = item["stat_type"],
                line      = item["line"],
                store     = True,
            )
        except Exception as e:
            logger.warning(f"Prediction failed for UD {item['player_id']} {item['stat_type']}: {e}")
            continue

        model_prob = float(pred["model_prob"])
        direction  = "OVER" if model_prob >= 0.5 else "UNDER"
        eff_prob   = model_prob if direction == "OVER" else (1 - model_prob)
        edge_pct   = round((eff_prob - 0.5) * 100, 2)

        tier = "NONE"
        if edge_pct > 0:
            for tier_name, threshold in TIER_THRESHOLDS:
                if edge_pct >= threshold:
                    tier = tier_name
                    break

        with get_conn() as conn:
            conn.execute("""
                INSERT OR REPLACE INTO underdog_edges
                  (underdog_line_id, player_id, game_id, stat_type, line_score,
                   model_prob, implied_prob, edge_pct, tier, model_direction, game_time, odds_type)
                VALUES (?, ?, ?, ?, ?, ?, 0.5, ?, ?, ?, ?, 'unknown')
            """, (
                item["line_id"], item["player_id"], game_id,
                item["stat_type"], item["line"],
                model_prob, edge_pct, tier, direction, item["game_time"],
            ))


def run_underdog_fetch():
    logger.info("Running Underdog fetch...")
    data = fetch_lines()
    if not data:
        return
    stored = parse_and_store_lines(data)
    compute_edges(stored)
    logger.info("Underdog fetch complete")
