"""
PrizePicks projections pull — SQLite version.
"""
import os
import json
import logging
import httpx
from datetime import datetime
from rapidfuzz import process, fuzz
from db import get_conn
from etl.injury_feed import normalize_name, is_risky

logger = logging.getLogger(__name__)

PP_BASE      = "https://api.prizepicks.com"
PP_LEAGUE_ID = 3  # WNBA

STAT_MAP = {
    "Points":        "PTS",
    "Rebounds":      "REB",
    "Assists":       "AST",
    "Pts+Rebs+Asts": "PRA",
    "Steals":        "STL",
    "Blocks":        "BLK",
    "3-PT Made":     "3PM",
    "Pts+Rebs":      "PR",
    "Pts+Asts":      "PA",
}

TIER_THRESHOLDS = [
    ("A",    9.0),
    ("B",    5.0),
    ("C",    3.0),
    ("NONE", 0.0),
]


def _upsert_status(key: str, value: str):
    with get_conn() as conn:
        conn.execute("""
            INSERT INTO system_status (key, value, updated_at)
            VALUES (?, ?, datetime('now'))
            ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at
        """, (key, value))


def get_cookie() -> str:
    cookie = os.getenv("PRIZEPICKS_COOKIE", "")
    if not cookie:
        with get_conn() as conn:
            cur = conn.execute(
                "SELECT value FROM system_status WHERE key = 'prizepicks_cookie'"
            )
            row = cur.fetchone()
            if row:
                cookie = row["value"] or ""

    # Strip accidental prefixes like "cookie\n" or "cookie: " that get pasted in
    cookie = cookie.strip()
    for prefix in ("cookie:", "cookie\n", "cookie "):
        if cookie.lower().startswith(prefix):
            cookie = cookie[len(prefix):].strip()

    return cookie


def fetch_projections() -> dict:
    cookie = get_cookie()

    headers = {
        "User-Agent":    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/147.0.0.0 Safari/537.36",
        "Accept":        "application/json",
        "Content-Type":  "application/json",
        "Referer":       "https://app.prizepicks.com/",
        "Origin":        "https://app.prizepicks.com",
        "X-Device-ID":   "892c3dc6-1007-4921-ad8a-02a61db5e29c",
        "X-Device-Info": "anonymousId=,name=,os=mac,osVersion=10.15.7,platform=web,appVersion=,gameMode=prizepools,stateCode=CA",
        "DNT":           "1",
    }
    # Add cookie if it looks like an actual cookie string (not a curl command)
    if cookie and not cookie.strip().startswith("curl"):
        headers["Cookie"] = cookie

    r = httpx.get(
        f"{PP_BASE}/projections",
        params={"league_id": PP_LEAGUE_ID, "per_page": 250, "single_stat": True,
                "state_code": "CA", "game_mode": "prizepools"},
        headers=headers,
        timeout=30,
    )

    if r.status_code in (401, 403):
        logger.error("PrizePicks cookie expired")
        _upsert_status("prizepicks_cookie_status", "expired")
        return {}

    if r.status_code == 429:
        retry_after = r.headers.get("Retry-After", "unknown")
        logger.warning(
            f"PrizePicks rate limited (429). Retry-After: {retry_after}s. "
            f"Backing off — scheduler will retry at next scheduled run."
        )
        _upsert_status("prizepicks_fetch_status", f"rate_limited:retry_after={retry_after}")
        return {}

    r.raise_for_status()
    _upsert_status("prizepicks_cookie_status", "active")
    _upsert_status("last_pp_fetch", datetime.utcnow().isoformat())

    return r.json()


def parse_and_store_projections(data: dict) -> list:
    if not data:
        return []

    # Wipe lines/edges for FUTURE games only before rebuilding from fresh fetch.
    # Strictly future (> now) so started-but-unsettled games keep their edges
    # until the 2:30am reconciler settles them. The old '-3 hours' lookback was
    # deleting evidence for early games on every evening fetch — pre-tip games
    # are still caught here since they're strictly in the future.
    # Delete edges before lines — prizepicks_edges.prizepicks_line_id FK blocks
    # the lines delete when foreign_keys=ON (enforced by get_conn).
    with get_conn() as conn:
        conn.execute("""
            DELETE FROM prizepicks_edges
            WHERE game_time > datetime('now')
        """)
        conn.execute("""
            DELETE FROM prizepicks_lines
            WHERE game_time > datetime('now')
        """)

    included = {f"{i['type']}:{i['id']}": i for i in data.get("included", [])}

    with get_conn() as conn:
        cur = conn.cursor()
        # Include NULL status as fallback — roster sync sets ACTIVE but
        # historical players loaded before sync may still be NULL
        cur.execute("SELECT id, name FROM players WHERE status = 'ACTIVE' OR status IS NULL")
        db_players   = {r["name"]: r["id"] for r in cur.fetchall()}
    player_names = list(db_players.keys())

    stored = []

    for proj in data.get("data", []):
        attrs = proj.get("attributes", {})
        rels  = proj.get("relationships", {})

        stat_type = STAT_MAP.get(attrs.get("stat_type", ""))
        if not stat_type:
            continue

        line_score = attrs.get("line_score")
        if line_score is None:
            continue
        line_score = float(line_score)

        game_time_str = attrs.get("start_time")
        game_time = (
            datetime.fromisoformat(game_time_str.replace("Z", "+00:00")).isoformat()
            if game_time_str else None
        )

        player_rel    = rels.get("new_player", {}).get("data", {})
        pp_player_id  = player_rel.get("id")
        player_inc    = included.get(f"new_player:{pp_player_id}", {})
        pp_player_name = player_inc.get("attributes", {}).get("display_name", "")

        if not pp_player_name or not player_names:
            continue

        # Normalize before fuzzy match (strips accents, suffixes like Jr./II)
        norm_pp_name = normalize_name(pp_player_name)
        norm_names   = {normalize_name(n): n for n in player_names}
        match = process.extractOne(norm_pp_name, list(norm_names.keys()), scorer=fuzz.token_set_ratio)
        if not match or match[1] < 88:
            continue

        db_player_name = norm_names[match[0]]
        player_id = db_players[db_player_name]

        # Skip players who are Out or Doubtful
        if is_risky(pp_player_name):
            logger.info(f"Skipping {pp_player_name} — injury status risky")
            continue

        # goblin = OVER only, demon = UNDER only, standard = either
        odds_type = attrs.get("odds_type", "standard") or "standard"

        with get_conn() as conn:
            cur = conn.execute("""
                INSERT INTO prizepicks_lines
                  (player_id, prizepicks_player_id, stat_type, line_score, game_time, raw_json, odds_type)
                VALUES (?, ?, ?, ?, ?, ?, ?)
            """, (player_id, pp_player_id, stat_type, line_score, game_time, json.dumps(attrs), odds_type))
            line_id = cur.lastrowid

        stored.append({
            "line_id":   line_id,
            "player_id": player_id,
            "stat_type": stat_type,
            "line":      line_score,
            "game_time": game_time,
            "odds_type": odds_type,
        })

    logger.info(f"Stored {len(stored)} PrizePicks lines")
    return stored


def compute_edges(stored_lines: list):
    from ml.predictor import predict_single

    failed_players: set[int] = set()

    for item in stored_lines:
        if item["player_id"] in failed_players:
            continue
        # Resolve game_id from game_time + player's team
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
            logger.debug(f"No DB game for player {item['player_id']} at {item['game_time']} — storing edge without game_id")

        odds_type = item.get("odds_type", "standard")

        # Low-line guard → WATCH tier: p_over uses a Normal approximation, which
        # breaks down on small discrete counts (line ≤ 2.5; PTS ≤ 5.5) and produces
        # inflated edges. Props stay on the board for data collection but are
        # down-tiered to WATCH (untrusted) until count stats get a proper
        # Poisson/NB distribution (Phase 3, roadmap item 10).
        _LOW_LINE_GUARD = {"STL": 2.5, "BLK": 2.5, "3PM": 2.5, "REB": 2.5, "AST": 2.5, "PTS": 5.5}
        _guard_ceiling = _LOW_LINE_GUARD.get(item["stat_type"])
        _is_watch = bool(_guard_ceiling and float(item["line"]) <= _guard_ceiling)

        try:
            pred = predict_single(
                player_id    = item["player_id"],
                game_id      = game_id,
                stat_type    = item["stat_type"],
                line         = item["line"],
                store        = odds_type not in ("goblin", "demon"),
            )
        except Exception as e:
            if "Not enough game logs" in str(e):
                failed_players.add(item["player_id"])
                logger.info(
                    f"Circuit-break: player {item['player_id']} has insufficient game logs"
                    f" — skipping all remaining lines for this player"
                )
            else:
                logger.warning(f"Prediction failed for {item['player_id']} {item['stat_type']}: {e}")
            continue

        model_prob = float(pred["model_prob"])

        # Force direction for demon/goblin picks — both are OVER only on PrizePicks
        if odds_type in ("goblin", "demon"):
            direction = "OVER"
        else:
            direction = "OVER" if model_prob >= 0.5 else "UNDER"

        eff_prob = model_prob if direction == "OVER" else (1 - model_prob)
        edge_pct = round((eff_prob - 0.5) * 100, 2)

        # If forced direction has no edge, don't recommend it
        tier = "NONE"
        if edge_pct > 0:
            for tier_name, threshold in TIER_THRESHOLDS:
                if edge_pct >= threshold:
                    tier = tier_name
                    break

        # Low-line guard override — after normal tier so it always wins
        if _is_watch:
            tier = "WATCH"

        with get_conn() as conn:
            conn.execute("""
                INSERT OR REPLACE INTO prizepicks_edges
                  (prizepicks_line_id, player_id, game_id, stat_type, line_score,
                   model_prob, implied_prob, edge_pct, tier, model_direction, game_time, odds_type)
                VALUES (?, ?, ?, ?, ?, ?, 0.5, ?, ?, ?, ?, ?)
            """, (
                item["line_id"], item["player_id"], game_id,
                item["stat_type"], item["line"],
                model_prob, edge_pct, tier, direction, item["game_time"], odds_type,
            ))


def run_prizepicks_fetch():
    logger.info("Running PrizePicks fetch...")
    data = fetch_projections()
    if not data:
        return
    stored = parse_and_store_projections(data)
    compute_edges(stored)
    logger.info("PrizePicks fetch complete")
