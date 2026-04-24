"""
The Odds API client — SQLite version.
"""
import os
import logging
from collections import defaultdict
import httpx
from rapidfuzz import process, fuzz
from db import get_conn
from etl.injury_feed import normalize_name

logger = logging.getLogger(__name__)

ODDS_API_KEY = os.getenv("THE_ODDS_API_KEY", "")
ODDS_BASE    = "https://api.the-odds-api.com/v4"
SPORT        = "basketball_wnba"

STAT_MAP = {
    "player_points":                     "PTS",
    "player_rebounds":                   "REB",
    "player_assists":                    "AST",
    "player_threes":                     "3PM",
    "player_steals":                     "STL",
    "player_blocks":                     "BLK",
    "player_points_rebounds_assists":    "PRA",
}


def fetch_props(bookmaker: str = "draftkings") -> list:
    if not ODDS_API_KEY:
        logger.warning("THE_ODDS_API_KEY not set — skipping odds fetch")
        return []

    client = httpx.Client(timeout=30)
    r = client.get(f"{ODDS_BASE}/sports/{SPORT}/events",
                   params={"apiKey": ODDS_API_KEY})
    r.raise_for_status()
    events = r.json()

    all_props = []
    for event in events:
        event_id = event["id"]
        for market_key in STAT_MAP:
            try:
                r2 = client.get(
                    f"{ODDS_BASE}/sports/{SPORT}/events/{event_id}/odds",
                    params={
                        "apiKey":      ODDS_API_KEY,
                        "regions":     "us",
                        "markets":     market_key,
                        "bookmakers":  bookmaker,
                        "oddsFormat":  "american",
                    }
                )
                r2.raise_for_status()
                all_props.append({
                    "event":     event,
                    "market":    market_key,
                    "stat_type": STAT_MAP[market_key],
                    "data":      r2.json(),
                })
            except Exception as e:
                logger.debug(f"Odds fetch skip {event_id}/{market_key}: {e}")

    return all_props


def ingest_odds():
    props_data = fetch_props()
    if not props_data:
        return

    with get_conn() as conn:
        cur = conn.cursor()
        cur.execute("SELECT id, name FROM players WHERE status = 'ACTIVE'")
        player_rows = cur.fetchall()

    player_name_map = {r["name"]: r["id"] for r in player_rows}
    player_names    = list(player_name_map.keys())

    prop_rows = defaultdict(lambda: {"over_odds": None, "under_odds": None, "line": None})

    with get_conn() as conn:
        cur = conn.cursor()
        for item in props_data:
            stat_type    = item["stat_type"]
            event        = item["event"]
            commence_time = event.get("commence_time")

            game_id = None
            if commence_time:
                # Match game by commence_time within ±2 hours
                cur.execute("""
                    SELECT id FROM games
                    WHERE ABS(
                        CAST(strftime('%s', game_time) AS INTEGER) -
                        CAST(strftime('%s', ?) AS INTEGER)
                    ) < 7200
                    LIMIT 1
                """, (commence_time,))
                game_row = cur.fetchone()
                game_id  = game_row["id"] if game_row else None

            for bookmaker in item["data"].get("bookmakers", []):
                for market in bookmaker.get("markets", []):
                    for outcome in market.get("outcomes", []):
                        player_name = outcome.get("description", "")
                        if not player_name or not player_names:
                            continue

                        # Normalize (accents, suffixes) before fuzzy match
                        norm_name = normalize_name(player_name)
                        norm_map  = {normalize_name(n): n for n in player_names}
                        match = process.extractOne(
                            norm_name, list(norm_map.keys()), scorer=fuzz.token_set_ratio
                        )
                        if not match or match[1] < 85:
                            continue

                        player_id = player_name_map[norm_map[match[0]]]
                        line      = float(outcome.get("point", 0))
                        key       = (player_id, stat_type, game_id, line)

                        if outcome.get("name") == "Over":
                            prop_rows[key]["over_odds"] = outcome.get("price")
                            prop_rows[key]["line"]      = line
                        elif outcome.get("name") == "Under":
                            prop_rows[key]["under_odds"] = outcome.get("price")
                            prop_rows[key]["line"]       = line

        for (player_id, stat_type, game_id, line), vals in prop_rows.items():
            conn.execute("""
                INSERT INTO prop_lines
                  (player_id, game_id, stat_type, line_score, source, over_odds, under_odds)
                VALUES (?, ?, ?, ?, 'odds_api', ?, ?)
            """, (player_id, game_id, stat_type, line, vals["over_odds"], vals["under_odds"]))

    logger.info("Odds ingest complete")
