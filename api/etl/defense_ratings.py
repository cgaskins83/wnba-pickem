"""
Compute team defensive ratings from player_logs — SQLite version.
No external API needed.
"""
import logging
from datetime import date
from db import get_conn

logger = logging.getLogger(__name__)


def compute_defense_ratings(season: int = None, as_of: date = None):
    if as_of is None:
        as_of = date.today()
    as_of_str = as_of.isoformat()
    season_val = season or 2025

    with get_conn() as conn:
        cur = conn.cursor()
        cur.execute("SELECT id FROM teams")
        teams = [r["id"] for r in cur.fetchall()]

        for team_id in teams:
            season_filter = "AND g.season = ?" if season else ""
            params = [team_id, as_of_str]
            if season:
                params.append(season)
            params.append(200)  # LIMIT

            cur.execute(f"""
                SELECT pl.points, pl.rebounds, pl.assists, pl.threes_made, p.position
                FROM player_logs pl
                JOIN games g   ON g.id  = pl.game_id
                JOIN players p ON p.id  = pl.player_id
                WHERE pl.opponent_id = ?
                  AND pl.exclude_blowout = 0
                  AND pl.exclude_injury_out = 0
                  AND pl.minutes >= 10
                  AND date(g.game_time) <= ?
                  {season_filter}
                ORDER BY g.game_time DESC
                LIMIT ?
            """, params)
            rows = cur.fetchall()

            if len(rows) < 10:
                continue

            def avg(col):
                vals = [float(r[col] or 0) for r in rows]
                return round(sum(vals) / len(vals) * 5, 2)

            drtg   = avg("points")
            reb_pg = avg("rebounds")
            ast_pg = avg("assists")
            pm3_pg = avg("threes_made")

            conn.execute("""
                INSERT INTO team_defense_ratings
                  (team_id, season, as_of_date, drtg,
                   opp_reb_rank, opp_ast_rank, opp_3pm_rank)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(team_id, season, as_of_date) DO UPDATE
                  SET drtg         = excluded.drtg,
                      opp_reb_rank = excluded.opp_reb_rank,
                      opp_ast_rank = excluded.opp_ast_rank,
                      opp_3pm_rank = excluded.opp_3pm_rank
            """, (team_id, season_val, as_of_str, drtg, reb_pg, ast_pg, pm3_pg))

        # Rank teams (1 = fewest pts allowed = best defense)
        # SQLite doesn't have UPDATE...FROM with CTE, so do it in Python
        cur.execute("""
            SELECT id, drtg, opp_reb_rank, opp_ast_rank, opp_3pm_rank
            FROM team_defense_ratings
            WHERE as_of_date = ?
            ORDER BY drtg ASC
        """, (as_of_str,))
        rating_rows = cur.fetchall()

        # Build sorted indices for each dimension
        def rank_by(rows, key):
            sorted_ids = [r["id"] for r in sorted(rows, key=lambda x: float(x[key] or 0))]
            return {rid: i + 1 for i, rid in enumerate(sorted_ids)}

        pts_ranks = rank_by(rating_rows, "drtg")
        reb_ranks = rank_by(rating_rows, "opp_reb_rank")
        ast_ranks = rank_by(rating_rows, "opp_ast_rank")
        pm3_ranks = rank_by(rating_rows, "opp_3pm_rank")

        for r in rating_rows:
            rid = r["id"]
            conn.execute("""
                UPDATE team_defense_ratings
                SET opp_pts_rank = ?, opp_reb_rank = ?,
                    opp_ast_rank = ?, opp_3pm_rank = ?
                WHERE id = ? AND as_of_date = ?
            """, (pts_ranks[rid], reb_ranks[rid],
                  ast_ranks[rid], pm3_ranks[rid], rid, as_of_str))

    logger.info(f"Defense ratings computed for {len(teams)} teams as of {as_of}")


def refresh_defense_ratings():
    with get_conn() as conn:
        cur = conn.cursor()
        cur.execute("SELECT DISTINCT season FROM games WHERE status = 'final'")
        seasons = [r["season"] for r in cur.fetchall()]

    for season in seasons:
        compute_defense_ratings(season=season, as_of=date.today())
