"""
Compute team defensive ratings from game logs already in the DB.
No external API needed — we derive everything from player_logs + games.

Defensive Rating = points allowed per 100 possessions (approximated).
Positional rank = avg pts/reb/ast allowed to players at each position.

Run after every historical ingest and nightly ETL.
"""
import logging
from datetime import date
from db import get_conn

logger = logging.getLogger(__name__)


def compute_defense_ratings(season: int = None, as_of: date = None):
    """
    For each team, compute:
    - drtg: pts allowed per game (simple avg — full pace adjustment needs possession data)
    - opp_pts/reb/ast/3pm rank (1 = stingiest defense)

    Uses the last 20 games each team has played as the rolling window.
    """
    if as_of is None:
        as_of = date.today()

    with get_conn() as conn:
        cur = conn.cursor()

        # Get all teams
        cur.execute("SELECT id FROM teams")
        teams = [r["id"] for r in cur.fetchall()]

        for team_id in teams:
            # Pull the last 20 opponent game logs vs this team
            cur.execute("""
                SELECT
                    pl.points, pl.rebounds, pl.assists, pl.threes_made,
                    pl.minutes, p.position
                FROM player_logs pl
                JOIN games g ON g.id = pl.game_id
                JOIN players p ON p.id = pl.player_id
                WHERE pl.opponent_id = %s
                  AND pl.exclude_blowout = FALSE
                  AND pl.exclude_injury_out = FALSE
                  AND pl.minutes >= 10
                  AND g.game_time::date <= %s
                  AND (%s IS NULL OR g.season = %s)
                ORDER BY g.game_time DESC
                LIMIT 200
            """, (team_id, as_of, season, season))
            rows = cur.fetchall()

            if len(rows) < 10:
                continue

            def avg(col):
                vals = [float(r[col] or 0) for r in rows]
                return round(sum(vals) / len(vals) * 5, 2)  # scale to per-game (5 starters)

            drtg   = avg("points")
            reb_pg = avg("rebounds")
            ast_pg = avg("assists")
            pm3_pg = avg("threes_made")

            cur.execute("""
                INSERT INTO team_defense_ratings
                  (team_id, season, as_of_date, drtg,
                   opp_reb_rank, opp_ast_rank, opp_3pm_rank)
                VALUES (%s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (team_id, season, as_of_date) DO UPDATE
                  SET drtg         = EXCLUDED.drtg,
                      opp_reb_rank = EXCLUDED.opp_reb_rank,
                      opp_ast_rank = EXCLUDED.opp_ast_rank,
                      opp_3pm_rank = EXCLUDED.opp_3pm_rank
            """, (team_id, season or 2025, as_of, drtg, reb_pg, ast_pg, pm3_pg))

        # Now rank teams (1 = best defense = fewest pts allowed)
        cur.execute("""
            WITH ranked AS (
                SELECT id,
                    RANK() OVER (ORDER BY drtg ASC)         AS pts_rank,
                    RANK() OVER (ORDER BY opp_reb_rank ASC) AS reb_rank,
                    RANK() OVER (ORDER BY opp_ast_rank ASC) AS ast_rank,
                    RANK() OVER (ORDER BY opp_3pm_rank ASC) AS pm3_rank
                FROM team_defense_ratings
                WHERE as_of_date = %s
            )
            UPDATE team_defense_ratings tdr
            SET opp_pts_rank  = r.pts_rank,
                opp_reb_rank  = r.reb_rank,
                opp_ast_rank  = r.ast_rank,
                opp_3pm_rank  = r.pm3_rank
            FROM ranked r
            WHERE tdr.id = r.id AND tdr.as_of_date = %s
        """, (as_of, as_of))

    logger.info(f"Defense ratings computed for {len(teams)} teams as of {as_of}")


def refresh_defense_ratings():
    """Refresh for all seasons present in the DB."""
    with get_conn() as conn:
        cur = conn.cursor()
        cur.execute("SELECT DISTINCT season FROM games WHERE status = 'final'")
        seasons = [r["season"] for r in cur.fetchall()]

    for season in seasons:
        compute_defense_ratings(season=season, as_of=date.today())
