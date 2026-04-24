"""
ETL Scheduler — runs all jobs on their cron schedules.
Start with: python scheduler.py

Boot sequence (first deploy):
  1. ensure_progress_table()
  2. ingest_three_seasons()    — 2022-2025, ~30-45 min, resumes on restart
  3. refresh_all_rolling()     — L3/L5/L10 windows
  4. refresh_defense_ratings() — opponent DRTG from our own logs
  5. trigger_model_training()  — train one GBM per stat type, AUC-gated
  6. run_slate_predictions()   — score today's props if any games exist

Subsequent restarts: skips already-ingested dates in seconds, checks
if models need retraining, and goes straight to scheduler.start().
"""
import logging
import os
import subprocess
from datetime import datetime
from apscheduler.schedulers.blocking import BlockingScheduler
from apscheduler.triggers.cron import CronTrigger

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s"
)
logger = logging.getLogger(__name__)

DATABASE_URL = os.getenv("DATABASE_URL", "")
ML_SERVICE_URL = os.getenv("ML_SERVICE_URL", "http://ml-service:8000")


# ── Helpers ─────────────────────────────────────────────────────────────────

def trigger_model_training():
    """POST /train-sync to ML service and wait for completion."""
    import httpx
    try:
        logger.info("Triggering model training on ML service...")
        r = httpx.post(f"{ML_SERVICE_URL}/train-sync", timeout=1800)  # 30 min max
        r.raise_for_status()
        results = r.json()
        for stat, meta in results.items():
            auc = meta.get("cv_auc", 0)
            status = meta.get("status", "?")
            rows = meta.get("rows", 0)
            meets = meta.get("meets_threshold", False)
            logger.info(f"  {stat}: AUC={auc:.3f} rows={rows} threshold={'PASS' if meets else 'FAIL'} status={status}")
        return results
    except Exception as e:
        logger.error(f"Model training failed: {e}")
        return {}


def trigger_slate_predictions():
    """Run predictions for today's games after training."""
    import httpx
    try:
        r = httpx.post(f"{ML_SERVICE_URL}/run-slate-sync", timeout=300)
        r.raise_for_status()
        result = r.json()
        logger.info(f"Slate predictions: {result.get('predictions', 0)} generated")
    except Exception as e:
        logger.warning(f"Slate predictions skipped: {e}")


def models_are_trained() -> bool:
    """Return True if at least one model artifact exists on the ML service."""
    import httpx
    try:
        r = httpx.get(f"{ML_SERVICE_URL}/models", timeout=10)
        r.raise_for_status()
        models = r.json()
        return any(m.get("cv_auc") for m in models.values())
    except Exception:
        return False


# ── Scheduled jobs ───────────────────────────────────────────────────────────

def nightly_etl():
    """2am ET — ingest last 2 days, refresh rolling stats + defense ratings."""
    from espn_client import ingest_last_n_days
    from rolling_stats import refresh_all_rolling
    from defense_ratings import refresh_defense_ratings
    logger.info("Starting nightly ETL")
    ingest_last_n_days(n=2)          # yesterday + today in case last night missed
    refresh_all_rolling()
    refresh_defense_ratings()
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


def weekly_retrain():
    """Monday 4am — retrain all models on fresh data."""
    logger.info("Weekly model retrain")
    trigger_model_training()
    trigger_slate_predictions()


def weekly_backup():
    """Sunday 3am — pg_dump to persistent disk at /app/backups."""
    if not DATABASE_URL:
        logger.warning("No DATABASE_URL — skipping backup")
        return

    backup_dir = os.getenv("BACKUP_DIR", "/app/backups")
    os.makedirs(backup_dir, exist_ok=True)
    ts = datetime.utcnow().strftime("%Y%m%d_%H%M")
    out_file = os.path.join(backup_dir, f"wnba_pickem_{ts}.sql.gz")

    try:
        result = subprocess.run(
            f'pg_dump "{DATABASE_URL}" | gzip > {out_file}',
            shell=True, capture_output=True, text=True
        )
        if result.returncode == 0:
            size_mb = os.path.getsize(out_file) / 1_048_576
            logger.info(f"Backup written: {out_file} ({size_mb:.1f} MB)")
        else:
            logger.error(f"Backup pg_dump failed: {result.stderr}")
    except Exception as e:
        logger.error(f"Backup error: {e}")

    # Keep only the last 4 backups on disk
    try:
        files = sorted(f for f in os.listdir(backup_dir) if f.endswith(".sql.gz"))
        for old in files[:-4]:
            os.remove(os.path.join(backup_dir, old))
            logger.info(f"Pruned old backup: {old}")
    except Exception as e:
        logger.warning(f"Backup pruning error: {e}")


# ── First-boot pipeline ──────────────────────────────────────────────────────

def initial_historical_load():
    """
    Full boot pipeline — runs once on first deploy, resumes on restart.

    Uses ingestion_progress row count as the guard (not player_logs count)
    so a worker restart mid-load picks up exactly where it left off.

    Pipeline:
      ingest 4 seasons → rolling stats → defense ratings → train models → score today
    """
    from espn_client import ensure_progress_table
    ensure_progress_table()

    from db import get_conn
    with get_conn() as conn:
        cur = conn.cursor()
        cur.execute("SELECT COUNT(*) AS n FROM ingestion_progress")
        ingested_dates = cur.fetchone()["n"]
        cur.execute("SELECT COUNT(*) AS n FROM player_logs")
        log_count = cur.fetchone()["n"]

    # 400+ ingested dates = all 4 seasons complete
    COMPLETE_THRESHOLD = 400
    already_complete = ingested_dates >= COMPLETE_THRESHOLD

    if already_complete:
        logger.info(
            f"Historical data complete: {ingested_dates} dates, {log_count} player-game rows"
        )
    else:
        logger.info(
            f"Resuming historical load — {ingested_dates} dates done "
            f"({log_count} player-game rows). This takes 30–45 min on first run."
        )

        from espn_client import ingest_three_seasons
        from odds_client import ingest_odds

        ingest_three_seasons(throttle=0.3)

        logger.info("Ingesting current odds...")
        try:
            ingest_odds()
        except Exception as e:
            logger.warning(f"Odds ingest skipped (no key?): {e}")

    # Always refresh rolling stats + defense ratings on boot
    # (cheap, idempotent, and catches any gaps from previous partial runs)
    logger.info("Refreshing rolling stats...")
    from rolling_stats import refresh_all_rolling
    refresh_all_rolling()

    logger.info("Refreshing defense ratings...")
    from defense_ratings import refresh_defense_ratings
    refresh_defense_ratings()

    # Train models if not already trained (or if data is fresh after first load)
    if not models_are_trained() or not already_complete:
        logger.info("Training ML models (this takes a few minutes)...")
        trigger_model_training()
    else:
        logger.info("Models already trained — skipping training")

    # Score today's slate if games exist
    trigger_slate_predictions()

    with get_conn() as conn:
        cur = conn.cursor()
        cur.execute("SELECT COUNT(*) AS n FROM player_logs")
        final = cur.fetchone()["n"]
    logger.info(f"Boot complete — {final} player-game rows, predictions ready")


# ── Main ─────────────────────────────────────────────────────────────────────

def run_scheduler():
    scheduler = BlockingScheduler(timezone="America/New_York")

    scheduler.add_job(nightly_etl,        CronTrigger(hour=2,  minute=0),               id="nightly_etl",        replace_existing=True)
    scheduler.add_job(nightly_reconcile,  CronTrigger(hour=2,  minute=30),              id="nightly_reconcile",  replace_existing=True)
    scheduler.add_job(prizepicks_morning, CronTrigger(hour=9,  minute=0),               id="pp_morning",          replace_existing=True)
    scheduler.add_job(prizepicks_midday,  CronTrigger(hour=12, minute=0),               id="pp_midday",           replace_existing=True)
    scheduler.add_job(
        lambda: __import__("odds_client").ingest_odds(),
        CronTrigger(hour=8, minute=30),
        id="odds_ingest", replace_existing=True,
    )
    scheduler.add_job(weekly_retrain,     CronTrigger(day_of_week="mon", hour=4,  minute=0), id="weekly_retrain",  replace_existing=True)
    scheduler.add_job(weekly_backup,      CronTrigger(day_of_week="sun", hour=3,  minute=0), id="weekly_backup",   replace_existing=True)

    logger.info("Scheduler registered:")
    for job in scheduler.get_jobs():
        logger.info(f"  {job.id}: {job.trigger}")

    try:
        initial_historical_load()
    except Exception as e:
        logger.error(f"Boot pipeline error: {e}", exc_info=True)

    logger.info("Entering scheduled mode")
    scheduler.start()


if __name__ == "__main__":
    run_scheduler()
