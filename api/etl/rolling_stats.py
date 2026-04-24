"""
Compute rolling window stats for all players — SQLite version.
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
    "PR":  "pr",
    "PA":  "pa",
}


def compute_rolling(player_id: int, stat_type: str, as_of: date, line: float = None):
    col = STAT_COLS[stat_type.upper()]
    with get_conn() as conn:
        cur = conn.cursor()
        cur.execute(f"""
            SELECT pl.{col} AS val, pl.is_home
            FROM player_logs pl
            JOIN games g ON g.id = pl.game_id
            WHERE pl.player_id = ?
              AND date(g.game_time) <= ?
              AND pl.exclude_blowout = 0
              AND pl.exclude_injury_out = 0
              AND pl.{col} IS NOT NULL
            ORDER BY g.game_time DESC
            LIMIT 10
        """, (player_id, as_of.isoformat()))
        rows = cur.fetchall()

        if not rows:
            return

        vals      = [float(r["val"]) for r in rows]
        home_vals = [float(r["val"]) for r in rows if r["is_home"]]
        away_vals = [float(r["val"]) for r in rows if not r["is_home"]]

        l3         = float(np.mean(vals[:3])) if len(vals) >= 3 else None
        l5         = float(np.mean(vals[:5])) if len(vals) >= 5 else l3
        l10        = float(np.mean(vals))
        season_avg = l10
        season_std = float(np.std(vals)) if len(vals) > 1 else 0.0
        home_avg   = float(np.mean(home_vals)) if home_vals else None
        away_avg   = float(np.mean(away_vals)) if away_vals else None
        hit_rate   = (sum(1 for v in vals if v >= line) / len(vals)) if line is not None else None

        conn.execute("""
            INSERT INTO player_rolling_stats
              (player_id, as_of_date, stat_type, l3_avg, l5_avg, l10_avg,
               season_avg, season_std, home_avg, away_avg,
               hit_rate_at_line, line_used, games_played)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)
            ON CONFLICT(player_id, as_of_date, stat_type) DO UPDATE
              SET l3_avg           = excluded.l3_avg,
                  l5_avg           = excluded.l5_avg,
                  l10_avg          = excluded.l10_avg,
                  season_avg       = excluded.season_avg,
                  season_std       = excluded.season_std,
                  home_avg         = excluded.home_avg,
                  away_avg         = excluded.away_avg,
                  hit_rate_at_line = excluded.hit_rate_at_line,
                  line_used        = excluded.line_used,
                  games_played     = excluded.games_played
        """, (
            player_id, as_of.isoformat(), stat_type,
            l3, l5, l10, season_avg, season_std,
            home_avg, away_avg, hit_rate, line, len(vals),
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

    now = date.today().isoformat()
    with get_conn() as conn:
        conn.execute("""
            INSERT INTO system_status (key, value, updated_at)
            VALUES ('last_etl_run', ?, datetime('now'))
            ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at
        """, (now,))

    logger.info("Rolling stats refresh complete")
