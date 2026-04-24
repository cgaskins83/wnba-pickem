"""
Compute rolling window stats for all players and store in player_rolling_stats.
Run after each ETL ingest.
"""
import logging
import numpy as np
from datetime import date
from db import get_conn

logger = logging.getLogger(__name__)

STAT_COLS = {
    "PTS": "points",
    "REB": "rebounds",
    "AST": "assists",
    "STL": "steals",
    "BLK": "blocks",
    "3PM": "threes_made",
    "PRA": "pra",
}


def compute_rolling(player_id: int, stat_type: str, as_of: date, line: float = None):
    col = STAT_COLS[stat_type]
    with get_conn() as conn:
        cur = conn.cursor()
        cur.execute(f"""
            SELECT pl.{col} AS val, pl.is_home, g.game_time
            FROM player_logs pl
            JOIN games g ON g.id = pl.game_id
            WHERE pl.player_id = %s
              AND g.game_time::date <= %s
              AND pl.exclude_blowout = FALSE
              AND pl.exclude_injury_out = FALSE
              AND pl.{col} IS NOT NULL
            ORDER BY g.game_time DESC
            LIMIT 10
        """, (player_id, as_of))
        rows = cur.fetchall()

        if not rows:
            return

        vals = [float(r["val"]) for r in rows]
        home_vals = [float(r["val"]) for r in rows if r["is_home"]]
        away_vals = [float(r["val"]) for r in rows if not r["is_home"]]

        l3 = float(np.mean(vals[:3])) if len(vals) >= 3 else None
        l5 = float(np.mean(vals[:5])) if len(vals) >= 5 else l3
        l10 = float(np.mean(vals))
        season_avg = l10
        season_std = float(np.std(vals)) if len(vals) > 1 else 0.0
        home_avg = float(np.mean(home_vals)) if home_vals else None
        away_avg = float(np.mean(away_vals)) if away_vals else None

        hit_rate = None
        if line is not None:
            hit_rate = sum(1 for v in vals if v >= line) / len(vals)

        cur.execute("""
            INSERT INTO player_rolling_stats
              (player_id, as_of_date, stat_type, l3_avg, l5_avg, l10_avg,
               season_avg, season_std, home_avg, away_avg,
               hit_rate_at_line, line_used, games_played)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
            ON CONFLICT (player_id, as_of_date, stat_type) DO UPDATE
              SET l3_avg = EXCLUDED.l3_avg, l5_avg = EXCLUDED.l5_avg,
                  l10_avg = EXCLUDED.l10_avg, season_avg = EXCLUDED.season_avg,
                  season_std = EXCLUDED.season_std, home_avg = EXCLUDED.home_avg,
                  away_avg = EXCLUDED.away_avg,
                  hit_rate_at_line = EXCLUDED.hit_rate_at_line,
                  line_used = EXCLUDED.line_used,
                  games_played = EXCLUDED.games_played
        """, (
            player_id, as_of, stat_type,
            l3, l5, l10, season_avg, season_std,
            home_avg, away_avg, hit_rate, line, len(vals)
        ))


def refresh_all_rolling():
    today = date.today()
    with get_conn() as conn:
        cur = conn.cursor()
        cur.execute("SELECT id FROM players WHERE status = 'ACTIVE'")
        players = [r["id"] for r in cur.fetchall()]

    logger.info(f"Refreshing rolling stats for {len(players)} players")
    for pid in players:
        for stat in STAT_COLS:
            try:
                compute_rolling(pid, stat, today)
            except Exception as e:
                logger.warning(f"Rolling stats failed pid={pid} stat={stat}: {e}")

    with get_conn() as conn:
        conn.cursor().execute("""
            INSERT INTO system_status (key, value, updated_at) VALUES ('last_etl_run', NOW()::text, NOW())
            ON CONFLICT (key) DO UPDATE SET value = NOW()::text, updated_at = NOW()
        """)
    logger.info("Rolling stats refresh complete")
