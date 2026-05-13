"""
ESPN WNBA API client — SQLite version. No API key required.
"""
import time
import httpx
import logging
from datetime import datetime, timedelta, date
from db import get_conn

BASE      = "https://site.api.espn.com/apis/site/v2/sports/basketball/wnba"
logger    = logging.getLogger(__name__)

client = httpx.Client(
    timeout=30.0,
    headers={"User-Agent": "WNBA-Pickem/1.0"},
    follow_redirects=True,
)

SEASON_WINDOWS = {
    2022: (date(2022, 5, 6),  date(2022, 10, 16)),
    2023: (date(2023, 5, 19), date(2023, 10, 22)),
    2024: (date(2024, 5, 14), date(2024, 10, 20)),
    2025: (date(2025, 5, 16), date(2025, 10, 20)),
    2026: (date(2026, 4, 25), date(2026, 10, 25)),  # preseason Apr 25, reg season May 8
}

CURRENT_SEASON = 2026


# ── Helpers ──────────────────────────────────────────────────────────────────

def _get(url: str, params: dict = None, retries: int = 3, backoff: float = 2.0) -> dict:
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
        except (httpx.HTTPStatusError, httpx.RequestError):
            if attempt == retries - 1:
                raise
            time.sleep(backoff * (2 ** attempt))
    return {}


def _parse_minutes(raw) -> float:
    s = str(raw or "0").strip()
    if ":" in s:
        parts = s.split(":")
        return int(parts[0]) + int(parts[1]) / 60
    try:
        return float(s)
    except ValueError:
        return 0.0


def fetch_scoreboard(date_str: str) -> dict:
    return _get(f"{BASE}/scoreboard", {"dates": date_str})


def fetch_game_summary(game_id: str) -> dict:
    return _get(f"{BASE}/summary", {"event": game_id})


def fetch_season_schedule(season: int) -> list:
    try:
        data = _get(f"{BASE}/scoreboard", {"dates": str(season), "seasontype": 2, "limit": 500})
        calendar_dates = data.get("leagues", [{}])[0].get("calendar", [])
        if calendar_dates:
            dates = sorted({d[:10].replace("-", "") for d in calendar_dates})
            logger.info(f"Season {season}: {len(dates)} game dates from calendar")
            return dates
    except Exception as e:
        logger.warning(f"Calendar fetch failed for {season}: {e}")

    start, end = SEASON_WINDOWS.get(season, (date(season, 5, 1), date(season, 10, 31)))
    end = min(end, date.today())
    dates = []
    d = start
    while d <= end:
        dates.append(d.strftime("%Y%m%d"))
        d += timedelta(days=1)
    logger.info(f"Season {season}: fallback {len(dates)}-day window")
    return dates


# ── DB helpers ────────────────────────────────────────────────────────────────

def upsert_team(conn, espn_id: str, name: str, abbr: str) -> int:
    conn.execute("""
        INSERT INTO teams (espn_id, name, abbreviation)
        VALUES (?, ?, ?)
        ON CONFLICT(espn_id) DO UPDATE
          SET name = excluded.name, abbreviation = excluded.abbreviation
    """, (espn_id, name, abbr))
    cur = conn.execute("SELECT id FROM teams WHERE espn_id = ?", (espn_id,))
    return cur.fetchone()["id"]


def upsert_player(conn, espn_id: str, name: str, team_id: int,
                  position: str, jersey: str) -> int:
    conn.execute("""
        INSERT INTO players (espn_id, name, team_id, position, jersey_number, updated_at)
        VALUES (?, ?, ?, ?, ?, datetime('now'))
        ON CONFLICT(espn_id) DO UPDATE
          SET name = excluded.name, team_id = excluded.team_id,
              position = excluded.position, updated_at = datetime('now')
    """, (espn_id, name, team_id, position, jersey))
    cur = conn.execute("SELECT id FROM players WHERE espn_id = ?", (espn_id,))
    return cur.fetchone()["id"]


def upsert_game(conn, espn_id: str, home_id: int, away_id: int,
                game_time, season: int, status: str,
                home_score=None, away_score=None) -> int:
    conn.execute("""
        INSERT INTO games
          (espn_id, home_team_id, away_team_id, game_time, season,
           status, home_score, away_score, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, datetime('now'))
        ON CONFLICT(espn_id) DO UPDATE
          SET game_time   = excluded.game_time,
              status      = excluded.status,
              home_score  = excluded.home_score,
              away_score  = excluded.away_score,
              updated_at  = datetime('now')
    """, (espn_id, home_id, away_id, game_time, season, status, home_score, away_score))
    cur = conn.execute("SELECT id FROM games WHERE espn_id = ?", (espn_id,))
    return cur.fetchone()["id"]


def _s(stats: dict, key: str, default=0):
    try:
        return float(stats.get(key, default) or default)
    except (ValueError, TypeError):
        return default


def _split(stats: dict, key: str) -> tuple[int, int]:
    """Parse ESPN combined 'made-attempted' fields like '7-15' or '1-1'."""
    raw = str(stats.get(key, "0-0") or "0-0").strip()
    if "-" in raw:
        try:
            parts = raw.split("-")
            return int(float(parts[0])), int(float(parts[1]))
        except (ValueError, IndexError):
            return 0, 0
    try:
        return int(float(raw)), 0
    except ValueError:
        return 0, 0


# ── Progress tracking ─────────────────────────────────────────────────────────

def mark_date_ingested(date_str: str, season: int):
    with get_conn() as conn:
        conn.execute("""
            INSERT INTO ingestion_progress (date_str, season)
            VALUES (?, ?)
            ON CONFLICT(date_str) DO UPDATE SET ingested_at = datetime('now')
        """, (date_str, season))


def is_date_ingested(date_str: str) -> bool:
    with get_conn() as conn:
        cur = conn.execute(
            "SELECT 1 FROM ingestion_progress WHERE date_str = ?", (date_str,)
        )
        return cur.fetchone() is not None


def ensure_progress_table():
    """Schema already creates this table; this is a no-op safety call."""
    pass


# ── Core ingest ───────────────────────────────────────────────────────────────

def ingest_date(date_str: str, season: int, throttle: float = 0.3) -> int:
    data   = fetch_scoreboard(date_str)
    events = data.get("events", [])
    if not events:
        mark_date_ingested(date_str, season)
        return 0

    ingested  = 0
    all_final = True   # set False if any game is still in progress/scheduled
    any_failed = False  # set True if any box score fetch throws

    with get_conn() as conn:
        for event in events:
            comp          = event["competitions"][0]
            game_espn_id  = event["id"]
            game_time_str = comp["date"].replace("Z", "+00:00")
            game_time     = datetime.fromisoformat(game_time_str).isoformat()

            state      = comp.get("status", {}).get("type", {}).get("state", "pre")
            status_map = {"pre": "scheduled", "in": "in_progress", "post": "final"}
            status     = status_map.get(state, "scheduled")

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
                                  game_time, season, status, home_score, away_score)

            is_blowout = 0
            if status == "final" and home_score is not None and away_score is not None:
                if abs(home_score - away_score) >= 20:
                    conn.execute("UPDATE games SET is_blowout = 1 WHERE id = ?", (game_id,))
                    is_blowout = 1

            if status != "final":
                all_final = False
                continue

            # Skip if box score already loaded
            cur = conn.execute(
                "SELECT COUNT(*) AS n FROM player_logs WHERE game_id = ?", (game_id,)
            )
            if cur.fetchone()["n"] > 0:
                ingested += 1
                continue

            try:
                summary = fetch_game_summary(game_espn_id)
                time.sleep(throttle)
            except Exception as e:
                logger.warning(f"Box score fetch failed {game_espn_id}: {e}")
                any_failed = True
                continue

            for block in summary.get("boxscore", {}).get("players", []):
                team_espn_id = block.get("team", {}).get("id")
                t_row = conn.execute(
                    "SELECT id FROM teams WHERE espn_id = ?", (team_espn_id,)
                ).fetchone()
                if not t_row:
                    continue
                db_team_id = t_row["id"]
                opp_id  = away_id if db_team_id == home_id else home_id
                is_home = int(db_team_id == home_id)

                for stat_group in block.get("statistics", []):
                    labels = stat_group.get("labels", [])
                    for entry in stat_group.get("athletes", []):
                        athlete   = entry.get("athlete", {})
                        stat_vals = entry.get("stats", [])

                        if not stat_vals or all(v == "--" for v in stat_vals):
                            continue

                        stats  = dict(zip(labels, stat_vals))
                        raw_mn = stats.get("MIN", "0")
                        if raw_mn in ("--", "", None):
                            continue

                        minutes = _parse_minutes(raw_mn)
                        if minutes == 0:
                            continue

                        exclude_injury = int(minutes < 5.0)

                        player_id = upsert_player(
                            conn,
                            athlete["id"],
                            athlete.get("displayName", "Unknown"),
                            db_team_id,
                            athlete.get("position", {}).get("abbreviation", ""),
                            athlete.get("jersey", ""),
                        )

                        pts = _s(stats, "PTS")
                        reb = _s(stats, "REB")
                        ast = _s(stats, "AST")
                        stl = _s(stats, "STL")
                        blk = _s(stats, "BLK")
                        tov = _s(stats, "TO")
                        pm  = _s(stats, "+/-")
                        # ESPN uses combined fields: "FG"="7-15", "FT"="5-5", "3PT"="1-1"
                        fgm, fga = _split(stats, "FG")
                        ftm, fta = _split(stats, "FT")
                        tpm, _   = _split(stats, "3PT")

                        # Composite stats
                        pra = pts + reb + ast
                        pr  = pts + reb
                        pa  = pts + ast

                        # Usage proxy: (FGA + 0.44*FTA + TOV) / minutes
                        # Correlates with true usage rate without needing team totals
                        usage_rate = round((fga + 0.44 * fta + tov) / max(minutes, 1), 4)

                        conn.execute("""
                            INSERT INTO player_logs
                              (player_id, game_id, team_id, opponent_id, is_home,
                               minutes, points, rebounds, assists, steals, blocks,
                               threes_made, turnovers, fg_made, fg_attempted,
                               ft_made, ft_attempted, plus_minus, usage_rate,
                               pra, pr, pa,
                               exclude_blowout, exclude_injury_out)
                            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                            ON CONFLICT(player_id, game_id) DO UPDATE
                              SET minutes          = excluded.minutes,
                                  points           = excluded.points,
                                  rebounds         = excluded.rebounds,
                                  assists          = excluded.assists,
                                  steals           = excluded.steals,
                                  blocks           = excluded.blocks,
                                  threes_made      = excluded.threes_made,
                                  turnovers        = excluded.turnovers,
                                  fg_made          = excluded.fg_made,
                                  fg_attempted     = excluded.fg_attempted,
                                  ft_made          = excluded.ft_made,
                                  ft_attempted     = excluded.ft_attempted,
                                  plus_minus       = excluded.plus_minus,
                                  usage_rate       = excluded.usage_rate,
                                  pra              = excluded.pra,
                                  pr               = excluded.pr,
                                  pa               = excluded.pa,
                                  exclude_blowout  = excluded.exclude_blowout,
                                  exclude_injury_out = excluded.exclude_injury_out
                        """, (
                            player_id, game_id, db_team_id, opp_id, is_home,
                            minutes, pts, reb, ast, stl, blk, tpm, tov,
                            fgm, fga, ftm, fta, pm, usage_rate,
                            pra, pr, pa, is_blowout, exclude_injury,
                        ))

            ingested += 1

    # Only mark complete when every game is final and no box score fetch failed.
    # If games are still in progress or ESPN errored, leave the date unmarked so
    # the next ingest run retries it rather than skipping it permanently.
    if all_final and not any_failed:
        mark_date_ingested(date_str, season)
    else:
        logger.info(
            f"Not marking {date_str} as ingested: all_final={all_final}, any_failed={any_failed}"
        )
    return ingested


def ingest_season(season: int, throttle: float = 0.3, skip_ingested: bool = True) -> dict:
    dates     = fetch_season_schedule(season)
    total     = len(dates)
    skipped   = processed = errors = 0

    logger.info(f"Season {season}: {total} dates to process")

    for i, date_str in enumerate(dates, 1):
        if skip_ingested and is_date_ingested(date_str):
            skipped += 1
            continue
        try:
            ingest_date(date_str, season, throttle=throttle)
            processed += 1
            if i % 10 == 0 or i == total:
                logger.info(f"  {season}: {i}/{total} ({processed} done, {skipped} skipped, {errors} err)")
        except Exception as e:
            errors += 1
            logger.error(f"  Failed {date_str}: {e}")
        time.sleep(0.1)

    logger.info(f"Season {season} done: {processed} processed, {skipped} skipped, {errors} errors")
    return {"season": season, "processed": processed, "skipped": skipped, "errors": errors}


def ingest_three_seasons(throttle: float = 0.3) -> list:
    results = []
    for season in [2022, 2023, 2024, 2025, 2026]:
        start, end = SEASON_WINDOWS.get(season, (date(season, 5, 1), date(season, 10, 31)))
        if min(end, date.today()) < start:
            logger.info(f"Season {season} hasn't started — skipping")
            continue
        logger.info(f"=== Season {season} ({start} → {min(end, date.today())}) ===")
        results.append(ingest_season(season, throttle=throttle))

    logger.info(f"Multi-season load complete: {sum(r['processed'] for r in results)} dates processed")
    return results


def sync_teams_from_espn() -> int:
    """
    Fetch the current WNBA team list from ESPN and upsert into the DB.
    This is the authoritative source — corrects any wrong ESPN IDs from the
    seed data and adds expansion teams automatically.
    Returns number of teams upserted.
    """
    try:
        data = _get(f"{BASE}/teams", {"limit": 100})
    except Exception as e:
        logger.warning(f"Team sync failed: {e}")
        return 0

    sports = data.get("sports", [])
    teams_raw = []
    for sport in sports:
        for league in sport.get("leagues", []):
            teams_raw.extend(league.get("teams", []))

    if not teams_raw:
        # Some ESPN responses nest differently
        teams_raw = data.get("teams", [])

    count = 0
    with get_conn() as conn:
        for entry in teams_raw:
            team = entry.get("team", entry)
            espn_id = str(team.get("id", ""))
            name    = team.get("displayName") or team.get("name", "")
            abbr    = team.get("abbreviation", "")
            if not espn_id or not name:
                continue
            upsert_team(conn, espn_id, name, abbr)
            count += 1

    logger.info(f"Team sync: {count} teams upserted from ESPN")
    return count


def sync_rosters_from_espn() -> dict:
    """
    For each team in the DB, fetch the current ESPN roster and upsert players.
    Marks players no longer on any active roster as INACTIVE.
    Returns {upserted: int, deactivated: int}.
    """
    with get_conn() as conn:
        teams = conn.execute("SELECT id, espn_id, name FROM teams").fetchall()

    seen_espn_ids: set[str] = set()
    upserted = 0

    for team in teams:
        try:
            data = _get(f"{BASE}/teams/{team['espn_id']}/roster")
        except Exception as e:
            logger.debug(f"Roster fetch failed team {team['name']}: {e}")
            continue

        athletes = data.get("athletes", [])
        # ESPN sometimes nests under "items" or returns a list of position groups
        if not athletes:
            athletes = []
            for group in data.get("roster", {}).get("items", []) or []:
                athletes.extend(group.get("athletes", [group]) if isinstance(group, dict) else [group])

        with get_conn() as conn:
            for athlete in athletes:
                espn_id  = str(athlete.get("id", ""))
                name     = athlete.get("displayName") or athlete.get("fullName", "")
                position = (athlete.get("position") or {}).get("abbreviation", "")
                jersey   = athlete.get("jersey", "")
                if not espn_id or not name:
                    continue
                seen_espn_ids.add(espn_id)
                upsert_player(conn, espn_id, name, team["id"], position, jersey)
                # Ensure active
                conn.execute(
                    "UPDATE players SET status = 'ACTIVE' WHERE espn_id = ?", (espn_id,)
                )
                upserted += 1

        time.sleep(0.2)

    # Deactivate players not seen in any current roster
    deactivated = 0
    if seen_espn_ids:
        with get_conn() as conn:
            cur = conn.execute("SELECT espn_id FROM players WHERE status = 'ACTIVE'")
            active = [r["espn_id"] for r in cur.fetchall()]
            for eid in active:
                if eid not in seen_espn_ids:
                    conn.execute(
                        "UPDATE players SET status = 'INACTIVE' WHERE espn_id = ?", (eid,)
                    )
                    deactivated += 1

    logger.info(f"Roster sync: {upserted} upserted, {deactivated} deactivated")
    return {"upserted": upserted, "deactivated": deactivated}


def ingest_last_n_days(n: int = 1, season: int = CURRENT_SEASON, throttle: float = 0.3):
    today = date.today()
    for i in range(n, -1, -1):
        d = today - timedelta(days=i)
        try:
            ingest_date(d.strftime("%Y%m%d"), season, throttle=throttle)
        except Exception as e:
            logger.error(f"Failed ingesting {d}: {e}")


def compute_team_defense_ratings() -> int:
    """
    Calculate team defensive ratings from game scores already in the DB.
    Uses points allowed per game as drtg proxy. Ranks teams within each season.
    Returns number of rows upserted.
    """
    today_str = date.today().isoformat()
    with get_conn() as conn:
        cur = conn.execute("""
            WITH team_games AS (
                SELECT home_team_id AS team_id, season,
                       away_score AS pts_allowed, home_score AS pts_scored
                FROM games WHERE status = 'final' AND away_score IS NOT NULL
                UNION ALL
                SELECT away_team_id, season,
                       home_score AS pts_allowed, away_score AS pts_scored
                FROM games WHERE status = 'final' AND home_score IS NOT NULL
            )
            SELECT team_id, season,
                   ROUND(AVG(pts_allowed), 2) AS avg_pts_allowed,
                   ROUND(AVG(pts_scored),  2) AS avg_pts_scored,
                   COUNT(*) AS games_played
            FROM team_games
            GROUP BY team_id, season
        """)
        rows = cur.fetchall()

        # Upsert drtg (avg pts allowed)
        for row in rows:
            conn.execute("""
                INSERT INTO team_defense_ratings (team_id, season, as_of_date, drtg)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(team_id, season, as_of_date)
                DO UPDATE SET drtg = excluded.drtg
            """, (row["team_id"], row["season"], today_str, row["avg_pts_allowed"]))

        # Compute within-season rank (1 = best defense = fewest pts allowed)
        cur = conn.execute("""
            SELECT id, team_id, season, drtg,
                   RANK() OVER (PARTITION BY season ORDER BY drtg ASC) AS rnk
            FROM team_defense_ratings
            WHERE as_of_date = ?
        """, (today_str,))
        for r in cur.fetchall():
            conn.execute(
                "UPDATE team_defense_ratings SET opp_pts_rank = ? WHERE id = ?",
                (r["rnk"], r["id"])
            )

    logger.info(f"Team defense ratings updated: {len(rows)} rows")
    return len(rows)


def update_game_implied_totals() -> int:
    """
    Populate games.home_implied_total / away_implied_total from each team's
    season-average points scored. Uses only games played before the target game
    to avoid data leakage.
    Returns number of games updated.
    """
    updated = 0
    with get_conn() as conn:
        # Get all final games that still have NULL implied totals
        cur = conn.execute("""
            SELECT g.id, g.home_team_id, g.away_team_id, g.season, g.game_time
            FROM games g
            WHERE g.status = 'final'
              AND (g.home_implied_total IS NULL OR g.away_implied_total IS NULL)
            ORDER BY g.game_time
        """)
        games = cur.fetchall()

        for game in games:
            gid      = game["id"]
            home_tid = game["home_team_id"]
            away_tid = game["away_team_id"]
            season   = game["season"]
            gtime    = game["game_time"]

            def team_avg_pts(tid):
                r = conn.execute("""
                    SELECT ROUND(AVG(
                        CASE WHEN g2.home_team_id = ? THEN g2.home_score
                             ELSE g2.away_score END
                    ), 1) AS avg_pts
                    FROM games g2
                    WHERE (g2.home_team_id = ? OR g2.away_team_id = ?)
                      AND g2.status = 'final'
                      AND g2.game_time < ?
                      AND g2.season = ?
                """, (tid, tid, tid, gtime, season)).fetchone()
                return r["avg_pts"] if r and r["avg_pts"] else None

            home_avg = team_avg_pts(home_tid)
            away_avg = team_avg_pts(away_tid)

            if home_avg is not None and away_avg is not None:
                conn.execute("""
                    UPDATE games SET home_implied_total = ?, away_implied_total = ?
                    WHERE id = ?
                """, (home_avg, away_avg, gid))
                updated += 1

    logger.info(f"Game implied totals updated: {updated} games")
    return updated


def reindex_box_scores(seasons: list[int] = None, throttle: float = 0.5) -> dict:
    """
    Clear player_logs and ingestion_progress for the given seasons, then re-ingest.
    This fixes data where ESPN labels were parsed incorrectly (e.g., 3PM, FGM).
    """
    if seasons is None:
        seasons = [2022, 2023, 2024, 2025]

    logger.info(f"Reindexing box scores for seasons: {seasons}")
    with get_conn() as conn:
        for season in seasons:
            # Delete player_logs for games in this season
            conn.execute("""
                DELETE FROM player_logs WHERE game_id IN (
                    SELECT id FROM games WHERE season = ?
                )
            """, (season,))
            # Clear ingestion_progress so dates are re-processed
            conn.execute("""
                DELETE FROM ingestion_progress WHERE season = ?
            """, (season,))
        logger.info(f"Cleared player_logs and progress for seasons {seasons}")

    results = []
    for season in seasons:
        results.append(ingest_season(season, throttle=throttle, skip_ingested=True))

    return {"seasons": results}
