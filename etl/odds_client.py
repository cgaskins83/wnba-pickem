"""
The Odds API client — pulls WNBA player props.
Free tier: 500 requests/month. Sign up at https://the-odds-api.com
"""
import os
import logging
import httpx
from rapidfuzz import process, fuzz
from db import get_conn

logger = logging.getLogger(__name__)
ODDS_API_KEY = os.getenv("THE_ODDS_API_KEY", "")
ODDS_BASE = "https://api.the-odds-api.com/v4"

# WNBA sport key on The Odds API
SPORT = "basketball_wnba"

STAT_MAP = {
    "player_points": "PTS",
    "player_rebounds": "REB",
    "player_assists": "AST",
    "player_threes": "3PM",
    "player_steals": "STL",
    "player_blocks": "BLK",
    "player_points_rebounds_assists": "PRA",
}


def fetch_props(bookmaker: str = "draftkings") -> list:
    if not ODDS_API_KEY:
        logger.warning("THE_ODDS_API_KEY not set — skipping odds fetch")
        return []

    client = httpx.Client(timeout=30)
    # Get event IDs first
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
                        "apiKey": ODDS_API_KEY,
                        "regions": "us",
                        "markets": market_key,
                        "bookmakers": bookmaker,
                        "oddsFormat": "american",
                    }
                )
                r2.raise_for_status()
                data = r2.json()
                all_props.append({
                    "event": event,
                    "market": market_key,
                    "stat_type": STAT_MAP[market_key],
                    "data": data,
                })
            except Exception as e:
                logger.debug(f"Odds fetch skip {event_id}/{market_key}: {e}")

    return all_props


def ingest_odds():
    props_data = fetch_props()
    if not props_data:
        return

    # Pre-load all active player names once for fuzzy matching
    with get_conn() as conn:
        cur = conn.cursor()
        cur.execute("SELECT id, name FROM players WHERE status = 'ACTIVE'")
        player_rows = cur.fetchall()
    player_name_map = {r["name"]: r["id"] for r in player_rows}
    player_names = list(player_name_map.keys())

    # Group Over/Under outcomes by (player, market, event) so we insert one row per prop
    from collections import defaultdict
    prop_rows = defaultdict(lambda: {"over_odds": None, "under_odds": None, "line": None})

    with get_conn() as conn:
        cur = conn.cursor()
        for item in props_data:
            stat_type = item["stat_type"]
            event = item["event"]
            commence_time = event.get("commence_time")

            # Resolve game_id by commence_time
            game_id = None
            if commence_time:
                cur.execute("""
                    SELECT id FROM games
                    WHERE ABS(EXTRACT(EPOCH FROM (game_time - %s::timestamptz))) < 7200
                    LIMIT 1
                """, (commence_time,))
                game_row = cur.fetchone()
                game_id = game_row["id"] if game_row else None

            for bookmaker in item["data"].get("bookmakers", []):
                for market in bookmaker.get("markets", []):
                    for outcome in market.get("outcomes", []):
                        player_name = outcome.get("description", "")
                        if not player_name or not player_names:
                            continue

                        # Fuzzy match full name — much safer than last-name-only
                        match = process.extractOne(
                            player_name, player_names, scorer=fuzz.token_set_ratio
                        )
                        if not match or match[1] < 85:
                            logger.debug(f"No odds player match: {player_name} (best={match})")
                            continue

                        player_id = player_name_map[match[0]]
                        line = float(outcome.get("point", 0))
                        key = (player_id, stat_type, game_id, line)

                        if outcome.get("name") == "Over":
                            prop_rows[key]["over_odds"] = outcome.get("price")
                            prop_rows[key]["line"] = line
                        elif outcome.get("name") == "Under":
                            prop_rows[key]["under_odds"] = outcome.get("price")
                            prop_rows[key]["line"] = line

        for (player_id, stat_type, game_id, line), vals in prop_rows.items():
            cur.execute("""
                INSERT INTO prop_lines
                  (player_id, game_id, stat_type, line_score, source, over_odds, under_odds)
                VALUES (%s, %s, %s, %s, 'odds_api', %s, %s)
            """, (player_id, game_id, stat_type, line,
                  vals["over_odds"], vals["under_odds"]))

    logger.info("Odds ingest complete")
