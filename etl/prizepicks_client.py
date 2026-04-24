"""
PrizePicks authenticated projections pull.
Requires a valid session cookie in PRIZEPICKS_COOKIE env var or system_status table.
league_id=7 = WNBA
"""
import os
import logging
import httpx
from datetime import datetime
from rapidfuzz import process, fuzz
from db import get_conn

logger = logging.getLogger(__name__)

PP_BASE = "https://api.prizepicks.com"
PP_LEAGUE_ID = 7  # WNBA

STAT_MAP = {
    "Points": "PTS",
    "Rebounds": "REB",
    "Assists": "AST",
    "Pts+Rebs+Asts": "PRA",
    "Steals": "STL",
    "Blocks": "BLK",
    "3-PT Made": "3PM",
    "Pts+Rebs": "PR",
    "Pts+Asts": "PA",
}

# Edge tier thresholds — must match predictor.py tier labels (A/B/C/NONE)
# Display names are mapped in the frontend
TIER_THRESHOLDS = [
    ("A",    9.0),
    ("B",    5.0),
    ("C",    3.0),
    ("NONE", 0.0),
]


def get_cookie() -> str:
    """Get cookie from env or DB fallback."""
    cookie = os.getenv("PRIZEPICKS_COOKIE", "")
    if not cookie:
        with get_conn() as conn:
            cur = conn.cursor()
            cur.execute("SELECT value FROM system_status WHERE key = 'prizepicks_cookie'")
            row = cur.fetchone()
            if row:
                cookie = row["value"] or ""
    return cookie


def set_cookie_status(status: str):
    with get_conn() as conn:
        conn.cursor().execute("""
            INSERT INTO system_status (key, value, updated_at) VALUES (%s, %s, NOW())
            ON CONFLICT (key) DO UPDATE SET value = %s, updated_at = NOW()
        """, ("prizepicks_cookie_status", status, status))


def fetch_projections() -> dict:
    cookie = get_cookie()
    if not cookie:
        logger.error("No PrizePicks cookie configured")
        set_cookie_status("missing")
        return {}

    headers = {
        "Cookie": cookie,
        "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)",
        "Accept": "application/json",
        "Referer": "https://app.prizepicks.com/",
    }

    client = httpx.Client(timeout=30)
    r = client.get(
        f"{PP_BASE}/projections",
        params={"league_id": PP_LEAGUE_ID, "per_page": 250, "single_stat": True},
        headers=headers,
    )

    if r.status_code in (401, 403):
        logger.error("PrizePicks cookie expired")
        set_cookie_status("expired")
        return {}

    r.raise_for_status()
    set_cookie_status("active")

    with get_conn() as conn:
        conn.cursor().execute("""
            INSERT INTO system_status (key, value, updated_at) VALUES ('last_pp_fetch', NOW()::text, NOW())
            ON CONFLICT (key) DO UPDATE SET value = NOW()::text, updated_at = NOW()
        """)

    return r.json()


def parse_and_store_projections(data: dict) -> list:
    """Parse PrizePicks projection response, store lines, run edge computation."""
    if not data:
        return []

    # Build included lookup (players, games)
    included = {f"{i['type']}:{i['id']}": i for i in data.get("included", [])}
    stored = []

    with get_conn() as conn:
        cur = conn.cursor()
        cur.execute("SELECT id, name FROM players WHERE status = 'ACTIVE'")
        db_players = {r["name"]: r["id"] for r in cur.fetchall()}
        player_names = list(db_players.keys())

    for proj in data.get("data", []):
        attrs = proj.get("attributes", {})
        rels = proj.get("relationships", {})

        stat_type_raw = attrs.get("stat_type", "")
        stat_type = STAT_MAP.get(stat_type_raw)
        if not stat_type:
            continue

        line_score = attrs.get("line_score")
        if line_score is None:
            continue
        line_score = float(line_score)

        game_time_str = attrs.get("start_time")
        game_time = datetime.fromisoformat(game_time_str.replace("Z", "+00:00")) if game_time_str else None

        # Player from included
        player_rel = rels.get("new_player", {}).get("data", {})
        pp_player_id = player_rel.get("id")
        player_inc = included.get(f"new_player:{pp_player_id}", {})
        pp_player_name = player_inc.get("attributes", {}).get("display_name", "")

        # Fuzzy match to DB player
        if not pp_player_name or not player_names:
            continue

        match = process.extractOne(pp_player_name, player_names,
                                   scorer=fuzz.token_set_ratio)
        if not match or match[1] < 88:
            logger.debug(f"No match for PP player: {pp_player_name} (best: {match})")
            continue

        db_player_name = match[0]
        player_id = db_players[db_player_name]

        with get_conn() as conn:
            cur = conn.cursor()
            cur.execute("""
                INSERT INTO prizepicks_lines
                  (player_id, prizepicks_player_id, stat_type, line_score, game_time, raw_json)
                VALUES (%s, %s, %s, %s, %s, %s)
                RETURNING id
            """, (player_id, pp_player_id, stat_type, line_score, game_time, str(attrs)))
            line_row = cur.fetchone()
            line_id = line_row["id"]

        stored.append({
            "line_id": line_id,
            "player_id": player_id,
            "player_name": pp_player_name,
            "stat_type": stat_type,
            "line": line_score,
            "game_time": game_time,
        })

    logger.info(f"Stored {len(stored)} PrizePicks lines")
    return stored


def compute_edges(stored_lines: list):
    """Match stored lines to ML predictions and compute edge tiers."""
    from predictor_client import get_latest_prediction

    with get_conn() as conn:
        cur = conn.cursor()
        for item in stored_lines:
            pred = get_latest_prediction(item["player_id"], item["stat_type"], item["line"])
            if pred is None:
                continue

            model_prob = float(pred["model_prob"])
            implied_prob = 0.5  # PrizePicks has no vig
            direction = "OVER" if model_prob >= 0.5 else "UNDER"
            effective_prob = model_prob if direction == "OVER" else (1 - model_prob)
            edge_pct = round((effective_prob - implied_prob) * 100, 2)

            # Tier assignment
            tier = "No Edge"
            for tier_name, threshold in TIER_THRESHOLDS:
                if edge_pct >= threshold:
                    tier = tier_name
                    break

            # Resolve game_id from games table by team + date
            cur.execute("""
                SELECT g.id FROM games g
                JOIN players p ON p.team_id IN (g.home_team_id, g.away_team_id)
                WHERE p.id = %s
                  AND DATE(g.game_time) = DATE(%s)
                LIMIT 1
            """, (item["player_id"], item["game_time"] or "now"))
            game_row = cur.fetchone()
            game_id = game_row["id"] if game_row else None

            cur.execute("""
                INSERT INTO prizepicks_edges
                  (prizepicks_line_id, player_id, game_id, stat_type, line_score,
                   model_prob, implied_prob, edge_pct, tier, model_direction, game_time)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            """, (
                item["line_id"], item["player_id"], game_id, item["stat_type"], item["line"],
                model_prob, implied_prob, edge_pct, tier, direction, item["game_time"]
            ))


def run_prizepicks_fetch():
    """Full pipeline: fetch → parse → edge compute."""
    logger.info("Running PrizePicks fetch...")
    data = fetch_projections()
    if not data:
        return
    stored = parse_and_store_projections(data)
    compute_edges(stored)
    logger.info("PrizePicks fetch complete")
