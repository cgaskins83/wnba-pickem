"""
ESPN WNBA API client — no API key required (public endpoints).
Docs: https://gist.github.com/nntrn/ee26cb2a0716de0947a0a4e9a157bc1c
"""
import time
import httpx
import logging
from datetime import datetime, timedelta, date
from db import get_conn

BASE = "https://site.api.espn.com/apis/site/v2/sports/basketball/wnba"
CORE_BASE = "https://sports.core.api.espn.com/v2/sports/basketball/leagues/wnba"

logger = logging.getLogger(__name__)

# Single shared client — reused across all calls
client = httpx.Client(
    timeout=30.0,
    headers={"User-Agent": "WNBA-Pickem/1.0"},
    follow_redirects=True,
)

# WNBA season date windows — only iterate game days within these ranges
# seasontype=2 = regular season, seasontype=3 = playoffs
SEASON_WINDOWS = {
    2022: (date(2022, 5, 6),  date(2022, 10, 16)),
    2023: (date(2023, 5, 19), date(2023, 10, 22)),
    2024: (date(2024, 5, 14), date(2024, 10, 20)),
    2025: (date(2025, 5, 16), date(2025, 12, 31)),  # end = today if in-season
}


# ── Low-level fetch helpers ─────────────────────────────────────────────────

def _get(url: str, params: dict = None, retries: int = 3, backoff: float = 2.0) -> dict:
    """GET with retry + exponential backoff."""
    for attempt in range(retries):
        try:
            r = client.get(url, params=params)
            if r.status_code == 429:
                wait = backoff * (2 ** attempt)
                logger.warning(f"Rate limited — sleeping {wait}s")
                time.sleep(wait)
                continue
            r.raise_for_status()
            return r.json()
        except httpx.HTTPStatusError as e:
            if attempt == retries - 1:
                raise
            time.sleep(backoff * (2 ** attempt))
        except httpx.RequestError as e:
            if attempt == retries - 1:
                raise
            time.sleep(backoff * (2 ** attempt))
    return {}


def fetch_scoreboard(date_str: str) -> dict:
    """Pull games for a specific date (YYYYMMDD)."""
    return _get(f"{BASE}/scoreboard", {"dates": date_str})


def fetch_game_summary(game_id: str) -> dict:
    return _get(f"{BASE}/summary", {"event": game_id})


def fetch_season_schedule(season: int) -> list[str]:
    """
    Return all ESPN game IDs for a given season using the scoreboard
    calendar endpoint, which gives us every game date so we only
    iterate dates that actually had games.
    Falls back to date-range iteration if the calendar endpoint fails.
    """
    # ESPN exposes a calendar of active dates for each season
    try:
        data = _get(f"{BASE}/scoreboard", {"dates": str(season), "seasontype": 2, "limit": 500})
        # Some ESPN responses embed a 'calendar' array with active date strings
        calendar_dates = data.get("leagues", [{}])[0].get("calendar", [])
        if calendar_dates:
            # calendar entries are ISO date strings like "2023-05-19T07:00Z"
            dates = sorted({d[:10].replace("-", "") for d in calendar_dates})
            logger.info(f"Season {season}: found {len(dates)} game dates from calendar")
            return dates
    except Exception as e:
        logger.warning(f"Calendar fetch failed for {season}: {e}")

    # Fallback: iterate every day in the season window and collect non-empty dates
    start, end = SEASON_WINDOWS.get(season, (date(season, 5, 1), date(season, 10, 31)))
    end = min(end, date.today())
    dates = []
    d = start
    while d <= end:
        dates.append(d.strftime("%Y%m%d"))
        d += timedelta(days=1)
    logger.info(f"Season {season}: falling back to {len(dates)}-day window scan")
    return dates


def fetch_roster(team_id: str) -> dict:
    return _get(f"{BASE}/teams/{team_id}/roster")


# ── DB upsert helpers ───────────────────────────────────────────────────────

def upsert_team(conn, espn_id: str, name: str, abbr: str) -> int:
    cur = conn.cursor()
    cur.execute("""
        INSERT INTO teams (espn_id, name, abbreviation)
        VALUES (%s, %s, %s)
        ON CONFLICT (espn_id) DO UPDATE
          SET name = EXCLUDED.name, abbreviation = EXCLUDED.abbreviation
        RETURNING id
    """, (espn_id, name, abbr))
    return cur.fetchone()["id"]


def upsert_player(conn, espn_id: str, name: str, team_id: int,
                  position: str, jersey: str) -> int:
    cur = conn.cursor()
    cur.execute("""
        INSERT INTO players (espn_id, name, team_id, position, jersey_number, updated_at)
        VALUES (%s, %s, %s, %s, %s, NOW())
        ON CONFLICT (espn_id) DO UPDATE
          SET name = EXCLUDED.name, team_id = EXCLUDED.team_id,
              position = EXCLUDED.position, updated_at = NOW()
        RETURNING id
    """, (espn_id, name, team_id, position, jersey))
    return cur.fetchone()["id"]


def upsert_game(conn, espn_id: str, home_id: int, away_id: int,
                game_time, season: int, status: str,
                home_score=None, away_score=None) -> int:
    cur = conn.cursor()
    cur.execute("""
        INSERT INTO games (espn_id, home_team_id, away_team_id, game_time, season,
                           status, home_score, away_score, updated_at)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, NOW())
        ON CONFLICT (espn_id) DO UPDATE
          SET status = EXCLUDED.status,
              home_score = EXCLUDED.home_score,
              away_score = EXCLUDED.away_score,
              updated_at = NOW()
        RETURNING id
    """, (espn_id, home_id, away_id, game_time, season, status,
          home_score, away_score))
    return cur.fetchone()["id"]


def parse_player_stat(stats_dict: dict, col: str, default=None):
    try:
        return float(stats_dict.get(col, default) or default)
    except (ValueError, TypeError):
        return default


def _parse_minutes(raw) -> float:
    """Parse ESPN minutes string: '32', '32:14', or '32.14' → float."""
    s = str(raw or "0").strip()
    if ":" in s:
        parts = s.split(":")
        return int(parts[0]) + int(parts[1]) / 60
    try:
        return float(s)
    except ValueError:
        return 0.0


# ── Progress tracking ───────────────────────────────────────────────────────

def mark_date_ingested(date_str: str, season: int):
    with get_conn() as conn:
        conn.cursor().execute("""
            INSERT INTO ingestion_progress (date_str, season, ingested_at)
            VALUES (%s, %s, NOW())
            ON CONFLICT (date_str) DO UPDATE SET ingested_at = NOW()
        """, (date_str, season))


def is_date_ingested(date_str: str) -> bool:
    with get_conn() as conn:
        cur = conn.cursor()
        cur.execute("SELECT 1 FROM ingestion_progress WHERE date_str = %s", (date_str,))
        return cur.fetchone() is not None


def ensure_progress_table():
    """Create progress tracking table if it doesn't exist."""
    with get_conn() as conn:
        conn.cursor().execute("""
            CREATE TABLE IF NOT EXISTS ingestion_progress (
                date_str  VARCHAR(8) PRIMARY KEY,
                season    INT NOT NULL,
                ingested_at TIMESTAMP DEFAULT NOW()
            )
        """)


# ── Core ingest for a single date ───────────────────────────────────────────

def ingest_date(date_str: str, season: int, throttle: float = 0.3):
    """
    Ingest all games and player logs for one date (YYYYMMDD).
    throttle: seconds to sleep after each box score fetch (be a good citizen).
    """
    data = fetch_scoreboard(date_str)
    events = data.get("events", [])
    if not events:
        mark_date_ingested(date_str, season)
        return 0

    ingested_games = 0

    with get_conn() as conn:
        for event in events:
            comp = event["competitions"][0]
            game_espn_id = event["id"]
            game_time = datetime.fromisoformat(
                comp["date"].replace("Z", "+00:00")
            )
            status_state = comp.get("status", {}).get("type", {}).get("state", "pre")
            status_map = {"pre": "scheduled", "in": "in_progress", "post": "final"}
            status = status_map.get(status_state, "scheduled")

            home_comp = next(c for c in comp["competitors"] if c["homeAway"] == "home")
            away_comp = next(c for c in comp["competitors"] if c["homeAway"] == "away")

            home_id = upsert_team(conn, home_comp["team"]["id"],
                                  home_comp["team"]["displayName"],
                                  home_comp["team"]["abbreviation"])
            away_id = upsert_team(conn, away_comp["team"]["id"],
                                  away_comp["team"]["displayName"],
                                  away_comp["team"]["abbreviation"])

            home_score = int(home_comp.get("score") or 0) if status == "final" else None
            away_score = int(away_comp.get("score") or 0) if status == "final" else None

            game_id = upsert_game(conn, game_espn_id, home_id, away_id,
                                  game_time, season, status,
                                  home_score, away_score)

            # Flag blowouts (margin ≥ 20)
            if status == "final" and home_score is not None and away_score is not None:
                if abs(home_score - away_score) >= 20:
                    conn.cursor().execute(
                        "UPDATE games SET is_blowout = TRUE WHERE id = %s", (game_id,)
                    )
                    is_blowout = True
                else:
                    is_blowout = False
            else:
                is_blowout = False

            if status != "final":
                continue

            # Check if we already have box score for this game
            cur = conn.cursor()
            cur.execute(
                "SELECT COUNT(*) AS n FROM player_logs WHERE game_id = %s", (game_id,)
            )
            if cur.fetchone()["n"] > 0:
                ingested_games += 1
                continue

            # Fetch box score
            try:
                summary = fetch_game_summary(game_espn_id)
                time.sleep(throttle)
            except Exception as e:
                logger.warning(f"Box score fetch failed {game_espn_id}: {e}")
                continue

            for player_stat_block in summary.get("boxscore", {}).get("players", []):
                team_espn_id = player_stat_block.get("team", {}).get("id")
                cur = conn.cursor()
                cur.execute("SELECT id FROM teams WHERE espn_id = %s", (team_espn_id,))
                team_row = cur.fetchone()
                if not team_row:
                    continue
                db_team_id = team_row["id"]
                opp_id = away_id if db_team_id == home_id else home_id
                is_home = db_team_id == home_id

                for athlete_stat in player_stat_block.get("statistics", []):
                    stat_labels = athlete_stat.get("labels", [])
                    for entry in athlete_stat.get("athletes", []):
                        athlete = entry.get("athlete", {})
                        stats_vals = entry.get("stats", [])

                        if not stats_vals or all(v == "--" for v in stats_vals):
                            continue

                        stats = dict(zip(stat_labels, stats_vals))
                        raw_min = stats.get("MIN", "0")
                        if raw_min in ("--", "", None):
                            continue

                        minutes = _parse_minutes(raw_min)
                        if minutes == 0:
                            continue

                        exclude_injury = minutes < 5.0

                        player_id = upsert_player(
                            conn,
                            athlete["id"],
                            athlete.get("displayName", "Unknown"),
                            db_team_id,
                            athlete.get("position", {}).get("abbreviation", ""),
                            athlete.get("jersey", ""),
                        )

                        def s(k):
                            return parse_player_stat(stats, k, 0)

                        cur.execute("""
                            INSERT INTO player_logs
                              (player_id, game_id, team_id, opponent_id, is_home,
                               minutes, points, rebounds, assists, steals, blocks,
                               threes_made, turnovers, fg_made, fg_attempted,
                               ft_made, ft_attempted, plus_minus,
                               exclude_blowout, exclude_injury_out)
                            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                            ON CONFLICT (player_id, game_id) DO UPDATE
                              SET minutes          = EXCLUDED.minutes,
                                  points           = EXCLUDED.points,
                                  rebounds         = EXCLUDED.rebounds,
                                  assists          = EXCLUDED.assists,
                                  steals           = EXCLUDED.steals,
                                  blocks           = EXCLUDED.blocks,
                                  threes_made      = EXCLUDED.threes_made,
                                  turnovers        = EXCLUDED.turnovers,
                                  fg_made          = EXCLUDED.fg_made,
                                  fg_attempted     = EXCLUDED.fg_attempted,
                                  ft_made          = EXCLUDED.ft_made,
                                  ft_attempted     = EXCLUDED.ft_attempted,
                                  plus_minus       = EXCLUDED.plus_minus,
                                  exclude_blowout  = EXCLUDED.exclude_blowout,
                                  exclude_injury_out = EXCLUDED.exclude_injury_out
                        """, (
                            player_id, game_id, db_team_id, opp_id, is_home,
                            minutes, s("PTS"), s("REB"), s("AST"), s("STL"), s("BLK"),
                            s("3PM"), s("TO"),
                            int(s("FGM")), int(s("FGA")),
                            int(s("FTM")), int(s("FTA")),
                            s("+/-"),
                            is_blowout, exclude_injury,
                        ))

            ingested_games += 1

    mark_date_ingested(date_str, season)
    return ingested_games


# ── Season-level and multi-season ingestion ─────────────────────────────────

def ingest_season(season: int, throttle: float = 0.3, skip_ingested: bool = True):
    """
    Ingest a full WNBA season.
    Uses season calendar to find game dates, skips already-ingested dates.
    throttle: seconds between box score fetches.
    """
    ensure_progress_table()
    dates = fetch_season_schedule(season)
    total = len(dates)
    skipped = 0
    processed = 0
    errors = 0

    logger.info(f"Season {season}: processing {total} dates")

    for i, date_str in enumerate(dates, 1):
        if skip_ingested and is_date_ingested(date_str):
            skipped += 1
            continue

        try:
            n = ingest_date(date_str, season, throttle=throttle)
            processed += 1
            if i % 10 == 0 or i == total:
                logger.info(
                    f"  Season {season}: {i}/{total} dates "
                    f"({processed} processed, {skipped} skipped, {errors} errors)"
                )
        except Exception as e:
            errors += 1
            logger.error(f"  Failed {date_str}: {e}")

        # Brief pause between dates to avoid hammering ESPN
        time.sleep(0.1)

    logger.info(
        f"Season {season} complete: {processed} processed, "
        f"{skipped} skipped, {errors} errors"
    )
    return {"season": season, "processed": processed, "skipped": skipped, "errors": errors}


def ingest_three_seasons(throttle: float = 0.3):
    """
    Load 2022, 2023, 2024 full seasons + 2025 to date.
    Skips already-ingested dates so safe to re-run / resume after crash.
    Expected: ~300–400 game dates × ~6 games × ~10 players = ~18k-24k player-game rows.
    At 0.3s throttle per box score: ~30-40 min total first run.
    """
    ensure_progress_table()
    results = []
    seasons = [2022, 2023, 2024, 2025]

    for season in seasons:
        start, end = SEASON_WINDOWS.get(season, (date(season, 5, 1), date(season, 10, 31)))
        effective_end = min(end, date.today())
        if effective_end < start:
            logger.info(f"Season {season} hasn't started yet — skipping")
            continue
        logger.info(f"=== Starting season {season} ({start} → {effective_end}) ===")
        result = ingest_season(season, throttle=throttle)
        results.append(result)

    total_games = sum(r["processed"] for r in results)
    logger.info(f"3-season load complete. Total dates processed: {total_games}")
    return results


# Backwards compat: nightly job still uses this
def ingest_last_n_days(n: int = 1, season: int = 2025, throttle: float = 0.3):
    """Ingest the last N days (used by nightly ETL job)."""
    ensure_progress_table()
    today = date.today()
    for i in range(n, -1, -1):
        d = today - timedelta(days=i)
        try:
            ingest_date(d.strftime("%Y%m%d"), season, throttle=throttle)
        except Exception as e:
            logger.error(f"Failed ingesting {d}: {e}")
