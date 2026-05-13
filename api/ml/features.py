"""
Feature engineering for WNBA prop predictions (SQLite version).
"""
import numpy as np
from datetime import datetime
from db import get_conn

def _weighted_l5(values: list, decay: float = 0.75) -> float:
    """Exponential decay average — most recent game weighted highest."""
    v = np.array(values[-5:], dtype=float)
    weights = np.array([decay ** i for i in range(len(v) - 1, -1, -1)])
    return float(np.average(v, weights=weights))


STAT_COL_MAP = {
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

FEATURE_COLUMNS = [
    "l3_avg", "l5_avg", "l10_avg", "season_avg", "season_std",
    "consistency", "home_avg", "away_avg", "hit_rate_at_line",
    "is_home", "is_back_to_back",
    "pace", "opp_drtg", "opp_def_rank", "implied_total",
    "minutes_proj", "usage_proj", "line", "line_vs_avg", "rest_days",
]

RANK_MAP = {
    "PTS": "opp_pts_rank", "PRA": "opp_pts_rank",
    "PR":  "opp_pts_rank", "PA":  "opp_pts_rank",
    "REB": "opp_reb_rank",
    "AST": "opp_ast_rank",
    "3PM": "opp_3pm_rank",
    "STL": "opp_stl_rank",
    "BLK": "opp_blk_rank",
}


def build_feature_row(player_id: int, game_id: int, stat_type: str, line: float) -> dict:
    col = STAT_COL_MAP.get(stat_type.upper())
    if not col:
        raise ValueError(f"Unknown stat_type: {stat_type}")

    with get_conn() as conn:
        cur = conn.cursor()

        # Current game info — needed for season filter and date context
        cur.execute("""
            SELECT home_team_id, away_team_id, pace,
                   home_implied_total, away_implied_total, game_time, season
            FROM games WHERE id = ?
        """, (game_id,))
        game = cur.fetchone()
        game_time_str = game["game_time"] if game else None
        game_date_str = game_time_str[:10] if game_time_str else None

        # Last 20 cleaned game logs before this game (needed for l20, hit_rate, minutes/usage)
        game_filter = "AND g.id != ?" if game_id else ""
        params = [player_id] + ([game_id] if game_id else [])
        cur.execute(f"""
            SELECT pl.{col} AS val, pl.is_home, pl.minutes, pl.usage_rate,
                   g.game_time
            FROM player_logs pl
            JOIN games g ON g.id = pl.game_id
            WHERE pl.player_id = ?
              {game_filter}
              AND pl.exclude_blowout = 0
              AND pl.exclude_injury_out = 0
              AND pl.{col} IS NOT NULL
            ORDER BY g.game_time DESC
            LIMIT 20
        """, params)
        logs = cur.fetchall()

        if len(logs) < 3:
            raise ValueError(f"Not enough game logs for player {player_id}")

        vals = [float(r["val"]) for r in logs]
        # Hit rate over full 20-game window — more stable than 10-game for stars
        hit_rate = sum(1 for v in vals if v >= line) / len(vals)

        # ── Rolling stats: prefer pre-computed table (has correct season_avg) ──
        rolling = None
        if game_date_str:
            cur.execute("""
                SELECT l3_avg, l5_avg, l10_avg, season_avg, season_std,
                       home_avg, away_avg
                FROM player_rolling_stats
                WHERE player_id = ? AND stat_type = ?
                  AND as_of_date <= ?
                ORDER BY as_of_date DESC LIMIT 1
            """, (player_id, stat_type.upper(), game_date_str))
            rolling = cur.fetchone()

        if rolling and rolling["l3_avg"] is not None:
            l3         = float(rolling["l3_avg"])
            l5         = float(rolling["l5_avg"] or rolling["l3_avg"])
            l10        = float(rolling["l10_avg"] or rolling["l5_avg"] or rolling["l3_avg"])
            season_avg = float(rolling["season_avg"] or l10)
            season_std = float(rolling["season_std"] or 1.0)
            home_avg   = float(rolling["home_avg"] or season_avg)
            away_avg   = float(rolling["away_avg"] or season_avg)
        else:
            # Compute from raw logs with correct current-season avg
            l3  = float(np.mean(vals[:3]))
            l5  = float(np.mean(vals[:5])) if len(vals) >= 5 else l3
            l10 = float(np.mean(vals[:10]))

            home_vals = [float(r["val"]) for r in logs if r["is_home"]]
            away_vals = [float(r["val"]) for r in logs if not r["is_home"]]
            home_avg  = float(np.mean(home_vals)) if home_vals else l10
            away_avg  = float(np.mean(away_vals)) if away_vals else l10

            # Season avg: use current-season games only once there are ≥ 10,
            # otherwise l10 (prior-season data) is more stable than a 1-2 game sample.
            season_avg = l10
            season_std = float(np.std(vals)) if len(vals) > 1 else 1.0
            if game and game["season"]:
                cur.execute(f"""
                    SELECT pl.{col} AS val
                    FROM player_logs pl
                    JOIN games g ON g.id = pl.game_id
                    WHERE pl.player_id = ?
                      AND g.season = ?
                      AND g.id != ?
                      AND pl.exclude_blowout = 0
                      AND pl.exclude_injury_out = 0
                      AND pl.{col} IS NOT NULL
                    ORDER BY g.game_time DESC
                """, (player_id, game["season"], game_id))
                season_rows = cur.fetchall()
                if len(season_rows) >= 10:
                    sv         = [float(r["val"]) for r in season_rows]
                    season_avg = float(np.mean(sv))
                    season_std = float(np.std(sv)) if len(sv) > 1 else 1.0

        # ── Consistency (coefficient of variation) ────────────────────────────
        # Low CV = star (reliably produces near mean). High CV = streaky/volatile.
        # A'ja Wilson PTS CV ≈ 0.25, bench player CV ≈ 0.60+
        consistency = round(season_std / max(season_avg, 1.0), 4)

        # ── Current game context ──────────────────────────────────────────────
        cur.execute("SELECT team_id FROM players WHERE id = ?", (player_id,))
        player = cur.fetchone()
        team_id = player["team_id"]

        if game:
            is_home = int(game["home_team_id"] == team_id)
            opp_id  = game["away_team_id"] if is_home else game["home_team_id"]

            raw_implied = game["home_implied_total"] if is_home else game["away_implied_total"]
            if raw_implied:
                implied_total = float(raw_implied)
            else:
                cur.execute("""
                    SELECT ROUND(AVG(
                        CASE WHEN g2.home_team_id = ? THEN g2.home_score ELSE g2.away_score END
                    ), 1) AS avg_pts
                    FROM games g2
                    WHERE (g2.home_team_id = ? OR g2.away_team_id = ?)
                      AND g2.status = 'final' AND g2.game_time < ?
                      AND g2.season = ?
                """, (team_id, team_id, team_id, game["game_time"], game["season"]))
                r = cur.fetchone()
                implied_total = float(r["avg_pts"]) if r and r["avg_pts"] else 80.0

            pace = float(game["pace"] or 83.0)
        else:
            is_home       = 0
            opp_id        = None
            implied_total = 80.0
            pace          = 83.0

        # ── Back-to-back ─────────────────────────────────────────────────────
        cur.execute("""
            SELECT g2.game_time FROM player_logs pl
            JOIN games g2 ON g2.id = pl.game_id
            WHERE pl.player_id = ? AND g2.id != ?
            ORDER BY g2.game_time DESC LIMIT 1
        """, (player_id, game_id))
        prev = cur.fetchone()
        cur.execute("SELECT game_time FROM games WHERE id = ?", (game_id,))
        cur_game = cur.fetchone()
        is_btb = 0
        if prev and cur_game:
            try:
                t1 = datetime.fromisoformat(str(cur_game["game_time"]).replace("Z", "+00:00"))
                t2 = datetime.fromisoformat(str(prev["game_time"]).replace("Z", "+00:00"))
                delta_hours = (t1 - t2).total_seconds() / 3600
                is_btb = int(0 < delta_hours <= 26)
            except Exception:
                pass

        # ── Rest days since last game ─────────────────────────────────────────
        rest_days = 3  # default: well-rested
        if logs and game_time_str:
            last_game_time = logs[0]["game_time"]
            if last_game_time:
                try:
                    t1 = datetime.fromisoformat(str(game_time_str).replace("Z", "+00:00"))
                    t2 = datetime.fromisoformat(str(last_game_time).replace("Z", "+00:00"))
                    rest_days = max(0, int((t1 - t2).total_seconds() / 86400))
                except Exception:
                    pass

        # ── Opponent defensive rating ─────────────────────────────────────────
        cur.execute("""
            SELECT drtg, opp_pts_rank, opp_reb_rank, opp_ast_rank,
                   opp_3pm_rank, opp_stl_rank, opp_blk_rank
            FROM team_defense_ratings
            WHERE team_id = ?
            ORDER BY as_of_date DESC LIMIT 1
        """, (opp_id,))
        drtg_row = cur.fetchone()
        drtg     = float(drtg_row["drtg"] or 100.0) if drtg_row else 100.0
        rank_col = RANK_MAP.get(stat_type.upper(), "opp_pts_rank")
        try:
            def_rank = float(drtg_row[rank_col] or 6.0) if drtg_row else 6.0
        except (KeyError, IndexError):
            def_rank = 6.0

        mins_vals  = [float(r["minutes"] or 0) for r in logs[:5] if r["minutes"]]
        usage_vals = [float(r["usage_rate"] or 0) for r in logs[:5] if r["usage_rate"]]
        minutes_proj = _weighted_l5(mins_vals,  decay=0.75) if mins_vals  else 28.0
        usage_proj   = _weighted_l5(usage_vals, decay=0.75) if usage_vals else 0.22

    return {
        "l3_avg":           round(l3,           3),
        "l5_avg":           round(l5,           3),
        "l10_avg":          round(l10,          3),
        "season_avg":       round(season_avg,   3),
        "season_std":       round(season_std,   3),
        "consistency":      consistency,
        "home_avg":         round(home_avg,     3),
        "away_avg":         round(away_avg,     3),
        "hit_rate_at_line": round(hit_rate,     4),
        "is_home":          is_home,
        "is_back_to_back":  is_btb,
        "pace":             round(pace,         2),
        "opp_drtg":         round(drtg,         2),
        "opp_def_rank":     round(def_rank,     1),
        "implied_total":    round(float(implied_total), 2),
        "minutes_proj":     round(minutes_proj, 2),
        "usage_proj":       round(usage_proj,   4),
        "line":             round(line,         2),
        "line_vs_avg":      round(line - season_avg, 3),
        "rest_days":        rest_days,
    }
