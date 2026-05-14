"""
Backtest endpoints — historical data loading and walk-forward backtest.

Workflow:
  1. POST /api/backtest/load-history   — pull 2022-2025 game logs from ESPN
  2. POST /api/backtest/run            — walk-forward backtest over loaded logs
  3. GET  /api/backtest/status         — how many backtest results exist

After running both, GET /api/calibration will have real data.
"""
from fastapi import APIRouter, BackgroundTasks, HTTPException
from pydantic import BaseModel
from db import get_conn

router = APIRouter()


class BacktestRunRequest(BaseModel):
    overwrite: bool = False   # set True to re-run on already-processed games


@router.post("/backtest/load-history")
def load_history(background_tasks: BackgroundTasks):
    """
    Pull all available WNBA game logs from ESPN (2022–present).
    Runs in the background — can take 5–20 min depending on ESPN rate limits.
    Check /api/status or logs to monitor progress.
    """
    def _run():
        from etl.espn_client import ingest_three_seasons
        from etl.rolling_stats import refresh_all_rolling
        from etl.defense_ratings import refresh_defense_ratings
        import logging
        log = logging.getLogger(__name__)
        log.info("Historical load started")
        results = ingest_three_seasons(throttle=0.4)
        log.info(f"Historical load done: {results}")
        refresh_all_rolling()
        refresh_defense_ratings()
        log.info("Post-ingest stats refresh complete")

    background_tasks.add_task(_run)
    return {"status": "started", "note": "Loading 2022–present game logs in background"}


@router.post("/backtest/load-history-sync")
def load_history_sync():
    """Synchronous version — blocks until complete. Use for small date ranges."""
    try:
        from etl.espn_client import ingest_three_seasons
        results = ingest_three_seasons(throttle=0.4)
        return {"status": "complete", "seasons": results}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/backtest/run")
def run_backtest(req: BacktestRunRequest, background_tasks: BackgroundTasks):
    """
    Walk-forward backtest over all loaded game logs.
    Uses L5 avg as proxy line. Stores HIT/MISS in pick_results (source='backtest').
    Runs in the background — check /api/backtest/status for progress.
    """
    def _run():
        from etl.backtest import run_backtest as _backtest
        import logging
        logging.getLogger(__name__).info("Backtest started")
        result = _backtest(overwrite=req.overwrite)
        logging.getLogger(__name__).info(f"Backtest done: {result}")

    background_tasks.add_task(_run)
    return {"status": "started", "overwrite": req.overwrite}


@router.post("/backtest/run-sync")
def run_backtest_sync(req: BacktestRunRequest):
    """Synchronous backtest — returns when complete. May take several minutes."""
    try:
        from etl.backtest import run_backtest as _backtest
        result = _backtest(overwrite=req.overwrite)
        return {"status": "complete", **result}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/backtest/reconcile/{date_str}")
def reconcile_date_endpoint(date_str: str):
    """
    Reconcile a specific date — YYYY-MM-DD format.
    Deletes existing live pick_results for that date first, then re-settles.
    Use when results were settled prematurely or game data was re-ingested.
    """
    from etl.results_reconciler import reconcile_date
    from datetime import date as date_type
    from db import get_conn
    try:
        target = date_type.fromisoformat(date_str)
    except ValueError:
        raise HTTPException(status_code=400, detail="date_str must be YYYY-MM-DD")

    with get_conn() as conn:
        cur = conn.execute("""
            DELETE FROM pick_results
            WHERE source IN ('live', 'live_underdog')
              AND date(settled_at) = ?
        """, (date_str,))
        deleted = cur.rowcount

    settled = reconcile_date(target)
    return {"date": date_str, "deleted": deleted, "settled": settled}


@router.post("/backtest/reconcile-all")
def reconcile_all(background_tasks: BackgroundTasks):
    """
    Reconcile all dates that have final games but unsettled edges.
    Use after the prizepicks_edges dedup migration wipes live pick_results.
    Runs in the background — check logs for progress.
    """
    def _run():
        from etl.results_reconciler import reconcile_date
        from db import get_conn
        from datetime import date
        import logging
        log = logging.getLogger(__name__)

        with get_conn() as conn:
            cur = conn.execute("""
                SELECT DISTINCT date(g.game_time) AS game_date
                FROM prizepicks_edges pe
                JOIN games g ON g.id = pe.game_id
                WHERE g.status = 'final'
                  AND pe.id NOT IN (
                      SELECT edge_id FROM pick_results WHERE edge_id IS NOT NULL
                  )
                ORDER BY game_date
            """)
            dates = [r[0] for r in cur.fetchall()]

        log.info(f"reconcile-all: {len(dates)} dates to process")
        total = 0
        for d in dates:
            n = reconcile_date(date.fromisoformat(d))
            log.info(f"Reconciled {n} picks for {d}")
            total += n
        log.info(f"reconcile-all complete: {total} picks settled across {len(dates)} dates")

    background_tasks.add_task(_run)
    return {"status": "started", "note": "Reconciling all unsettled dates in background"}


@router.post("/backtest/reconcile")
def reconcile_results(background_tasks: BackgroundTasks):
    """
    Reconcile yesterday's pick results — marks edges as HIT/MISS in pick_results.
    Runs automatically at 2:30am ET; use this to trigger manually after games.
    """
    def _run():
        from etl.results_reconciler import reconcile_date
        from datetime import date, timedelta
        import logging
        log = logging.getLogger(__name__)
        # Reconcile today and yesterday to catch late-finishing games
        for d in [date.today(), date.today() - timedelta(days=1)]:
            n = reconcile_date(d)
            log.info(f"Reconciled {n} picks for {d}")

    background_tasks.add_task(_run)
    return {"status": "started", "note": "Reconciling results in background"}


@router.delete("/backtest/ingestion-progress/{date_str}")
def clear_ingestion_progress(date_str: str):
    """
    Remove a date from ingestion_progress so the next sync re-fetches it.
    Use when a date was marked as ingested prematurely (e.g. games still in progress).
    date_str format: YYYYMMDD
    """
    with get_conn() as conn:
        cur = conn.execute(
            "DELETE FROM ingestion_progress WHERE date_str = ?", (date_str,)
        )
        deleted = cur.rowcount
    return {"date_str": date_str, "deleted": deleted}


@router.get("/backtest/status")
def backtest_status():
    """Summary of backtest results currently in pick_results."""
    with get_conn() as conn:
        cur = conn.cursor()

        cur.execute("""
            SELECT
                source,
                COUNT(*) AS total,
                SUM(CASE WHEN result = 'HIT' THEN 1 ELSE 0 END) AS hits,
                ROUND(AVG(CASE WHEN result = 'HIT' THEN 1.0 ELSE 0.0 END) * 100, 1) AS hit_rate_pct,
                COUNT(DISTINCT player_id) AS unique_players,
                COUNT(DISTINCT game_id)   AS unique_games
            FROM pick_results
            GROUP BY source
        """)
        by_source = cur.fetchall()

        cur.execute("""
            SELECT
                tier,
                source,
                COUNT(*) AS total,
                SUM(CASE WHEN result = 'HIT' THEN 1 ELSE 0 END) AS hits,
                ROUND(AVG(CASE WHEN result = 'HIT' THEN 1.0 ELSE 0.0 END) * 100, 1) AS hit_rate_pct
            FROM pick_results
            WHERE tier != 'NONE'
            GROUP BY tier, source
            ORDER BY CASE tier WHEN 'A' THEN 1 WHEN 'B' THEN 2 WHEN 'C' THEN 3 ELSE 4 END, source
        """)
        by_tier = cur.fetchall()

        cur.execute("""
            SELECT COUNT(DISTINCT date(g.game_time)) AS ingested_dates,
                   MIN(g.game_time) AS earliest_game,
                   MAX(g.game_time) AS latest_game,
                   COUNT(DISTINCT g.id) AS total_games
            FROM games g WHERE g.status = 'final'
        """)
        game_stats = cur.fetchone()

    return {
        "game_data":  dict(game_stats) if game_stats else {},
        "by_source":  [dict(r) for r in by_source],
        "by_tier":    [dict(r) for r in by_tier],
    }
