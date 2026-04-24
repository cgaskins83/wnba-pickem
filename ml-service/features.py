"""
Feature engineering for WNBA prop predictions.
Builds a feature row for a given player / game / stat_type / line combination.
"""
import pandas as pd
import numpy as np
from db import get_conn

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


def build_feature_row(player_id: int, game_id: int, stat_type: str, line: float) -> dict:
    col = STAT_COL_MAP.get(stat_type.upper())
    if not col:
        raise ValueError(f"Unknown stat_type: {stat_type}")

    with get_conn() as conn:
        cur = conn.cursor()

        # ── Last 10 game logs (excluding blowouts/injury absences) ──
        cur.execute("""
            SELECT pl.{col}, pl.is_home, pl.is_back_to_back, pl.minutes,
                   pl.usage_rate, g.game_time
            FROM player_logs pl
            JOIN games g ON g.id = pl.game_id
            WHERE pl.player_id = %s
              AND g.id != %s
              AND pl.exclude_blowout = FALSE
              AND pl.exclude_injury_out = FALSE
              AND pl.{col} IS NOT NULL
            ORDER BY g.game_time DESC
            LIMIT 10
        """.format(col=col), (player_id, game_id))
        logs = cur.fetchall()

        if len(logs) < 3:
            raise ValueError(f"Not enough game logs for player {player_id}")

        vals = [float(r[col]) for r in logs]
        l3 = np.mean(vals[:3])
        l5 = np.mean(vals[:5]) if len(vals) >= 5 else l3
        l10 = np.mean(vals)
        season_avg = l10
        season_std = np.std(vals) if len(vals) > 1 else 1.0

        home_vals = [float(r[col]) for r in logs if r["is_home"]]
        away_vals = [float(r[col]) for r in logs if not r["is_home"]]
        home_avg = np.mean(home_vals) if home_vals else season_avg
        away_avg = np.mean(away_vals) if away_vals else season_avg

        # Hit rate at current line using last 10
        hit_rate = sum(1 for v in vals if v >= line) / len(vals)

        # ── Current game context ──
        cur.execute("""
            SELECT g.home_team_id, g.away_team_id, g.pace,
                   g.home_implied_total, g.away_implied_total
            FROM games g WHERE g.id = %s
        """, (game_id,))
        game = cur.fetchone()

        cur.execute("SELECT team_id FROM players WHERE id = %s", (player_id,))
        player = cur.fetchone()
        team_id = player["team_id"]

        is_home = game["home_team_id"] == team_id
        opp_id = game["away_team_id"] if is_home else game["home_team_id"]
        implied_total = game["home_implied_total"] if is_home else game["away_implied_total"]
        if implied_total is None:
            implied_total = 75.0  # WNBA average

        pace = float(game["pace"] or 88.0)

        # ── Back-to-back check ──
        cur.execute("""
            SELECT g2.game_time FROM player_logs pl
            JOIN games g2 ON g2.id = pl.game_id
            WHERE pl.player_id = %s AND g2.id != %s
            ORDER BY g2.game_time DESC LIMIT 1
        """, (player_id, game_id))
        prev = cur.fetchone()
        cur.execute("SELECT game_time FROM games WHERE id = %s", (game_id,))
        cur_game = cur.fetchone()
        is_btb = False
        if prev and cur_game:
            # Use total_seconds so a 20-hour gap (< 1 full day) still counts as B2B
            delta_hours = (cur_game["game_time"] - prev["game_time"]).total_seconds() / 3600
            is_btb = delta_hours <= 26  # 26h window covers same-day + early-next-day tips

        # ── Opponent defensive rating vs position ──
        cur.execute("""
            SELECT drtg, opp_pts_rank, opp_reb_rank, opp_ast_rank, opp_3pm_rank
            FROM team_defense_ratings
            WHERE team_id = %s
            ORDER BY as_of_date DESC LIMIT 1
        """, (opp_id,))
        drtg_row = cur.fetchone()
        drtg = float(drtg_row["drtg"] or 100.0) if drtg_row else 100.0

        rank_map = {
            "PTS": "opp_pts_rank", "PRA": "opp_pts_rank", "PR": "opp_pts_rank", "PA": "opp_pts_rank",
            "REB": "opp_reb_rank",
            "AST": "opp_ast_rank",
            "3PM": "opp_3pm_rank",
            "STL": "opp_pts_rank",
            "BLK": "opp_pts_rank",
        }
        def_rank = float(drtg_row[rank_map.get(stat_type.upper(), "opp_pts_rank")] or 6.0) if drtg_row else 6.0

        # ── Minutes projection (avg of last 5) ──
        mins_vals = [float(r["minutes"] or 0) for r in logs[:5] if r["minutes"]]
        minutes_proj = np.mean(mins_vals) if mins_vals else 28.0

        # ── Usage rate (avg of last 5) ──
        usage_vals = [float(r["usage_rate"] or 0) for r in logs[:5] if r["usage_rate"]]
        usage_proj = np.mean(usage_vals) if usage_vals else 0.22

        feature = {
            "l3_avg": round(l3, 3),
            "l5_avg": round(l5, 3),
            "l10_avg": round(l10, 3),
            "season_avg": round(season_avg, 3),
            "season_std": round(season_std, 3),
            "home_avg": round(home_avg, 3),
            "away_avg": round(away_avg, 3),
            "hit_rate_at_line": round(hit_rate, 4),
            "is_home": int(is_home),
            "is_back_to_back": int(is_btb),
            "pace": round(pace, 2),
            "opp_drtg": round(drtg, 2),
            "opp_def_rank": round(def_rank, 1),
            "implied_total": round(float(implied_total or 75.0), 2),
            "minutes_proj": round(minutes_proj, 2),
            "usage_proj": round(usage_proj, 4),
            "line": round(line, 2),
            "line_vs_avg": round(line - season_avg, 3),
        }

    return feature


FEATURE_COLUMNS = [
    "l3_avg", "l5_avg", "l10_avg", "season_avg", "season_std",
    "home_avg", "away_avg", "hit_rate_at_line", "is_home", "is_back_to_back",
    "pace", "opp_drtg", "opp_def_rank", "implied_total",
    "minutes_proj", "usage_proj", "line", "line_vs_avg",
]
