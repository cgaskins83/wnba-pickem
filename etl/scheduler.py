"""
ETL Scheduler — runs all jobs on their cron schedules.
Start with: python scheduler.py
"""
import logging
import os
from apscheduler.schedulers.blocking import BlockingScheduler
from apscheduler.triggers.cron import CronTrigger

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s"
)
logger = logging.getLogger(__name__)


def nightly_etl():
    """2am ET — ingest yesterday + today, refresh rolling stats."""
    from espn_client import ingest_last_n_days
    from rolling_stats import refresh_all_rolling
    logger.info("Starting nightly ETL")
    ingest_last_n_days(n=1)
    refresh_all_rolling()
    logger.info("Nightly ETL complete")


def prizepicks_morning():
    from prizepicks_client import run_prizepicks_fetch
    logger.info("Running 9am PrizePicks fetch")
    run_prizepicks_fetch()


def prizepicks_midday():
    from prizepicks_client import run_prizepicks_fetch
    logger.info("Running 12pm PrizePicks fetch")
    run_prizepicks_fetch()


def nightly_reconcile():
    from results_reconciler import reconcile_date
    logger.info("Running results reconciliation")
    reconcile_date()


def initial_historical_load():
    """
    On first boot: load 2022–2025 seasons if DB has fewer than 1000 player logs.
    Safe to re-run — already-ingested dates are skipped via ingestion_progress table.
    Estimated time on first run: 30–45 min at 0.3s throttle per box score.
    """
    from db import get_conn
    with get_conn() as conn:
        cur = conn.cursor()
        cur.execute("SELECT COUNT(*) AS n FROM player_logs")
        log_count = cur.fetchone()["n"]

    # Also check how many seasons are fully ingested
    try:
        from db import get_conn as _gc
        with _gc() as conn:
            cur = conn.cursor()
            cur.execute("""
                SELECT COUNT(*) AS n FROM ingestion_progress
            """)
            progress_count = cur.fetchone()["n"]
    except Exception:
        progress_count = 0

    if log_count >= 1000:
        logger.info(f"DB has {log_count} player logs — historical load already done")
        return

    logger.info(
        f"DB has {log_count} logs ({progress_count} dates tracked). "
        f"Starting 3-season historical load (2022–2025)..."
    )

    from espn_client import ingest_three_seasons, ensure_progress_table
    from rolling_stats import refresh_all_rolling
    from odds_client import ingest_odds

    ensure_progress_table()

    # Throttle: 0.3s between box score fetches — polite to ESPN's servers.
    # ~500 game dates × avg 5 games/night × 0.3s = ~12 min for the fetches alone.
    # Total wall time with rolling stats: ~30-45 min.
    ingest_three_seasons(throttle=0.3)

    logger.info("Computing rolling stats over full history...")
    refresh_all_rolling()

    logger.info("Ingesting current odds...")
    try:
        ingest_odds()
    except Exception as e:
        logger.warning(f"Odds ingest skipped: {e}")

    # Log the total
    from db import get_conn as _gc
    with _gc() as conn:
        cur = conn.cursor()
        cur.execute("SELECT COUNT(*) AS n FROM player_logs")
        final_count = cur.fetchone()["n"]
    logger.info(f"Historical load complete. Total player-game rows: {final_count}")


def run_scheduler():
    scheduler = BlockingScheduler(timezone="America/New_York")

    scheduler.add_job(nightly_etl,       CronTrigger(hour=2,  minute=0),  id="nightly_etl",       replace_existing=True)
    scheduler.add_job(nightly_reconcile, CronTrigger(hour=2,  minute=30), id="nightly_reconcile", replace_existing=True)
    scheduler.add_job(prizepicks_morning, CronTrigger(hour=9,  minute=0),  id="pp_morning",         replace_existing=True)
    scheduler.add_job(prizepicks_midday,  CronTrigger(hour=12, minute=0),  id="pp_midday",          replace_existing=True)
    scheduler.add_job(
        lambda: __import__("odds_client").ingest_odds(),
        CronTrigger(hour=8, minute=30),
        id="odds_ingest", replace_existing=True,
    )

    logger.info("Scheduler started:")
    for job in scheduler.get_jobs():
        logger.info(f"  {job.id}: {job.trigger}")

    try:
        initial_historical_load()
    except Exception as e:
        logger.error(f"Historical load error: {e}", exc_info=True)

    scheduler.start()


if __name__ == "__main__":
    run_scheduler()
