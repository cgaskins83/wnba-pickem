"""
Background scheduler — runs as part of the FastAPI lifespan.
All ETL crons run in-process alongside the API server.
"""
import logging
import os
from datetime import datetime
from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger

logger = logging.getLogger(__name__)


# ── Scheduled job functions ───────────────────────────────────────────────────

def nightly_etl():
    from etl.espn_client import ingest_last_n_days
    from etl.rolling_stats import refresh_all_rolling
    from etl.defense_ratings import refresh_defense_ratings
    logger.info("Starting nightly ETL")
    ingest_last_n_days(n=2)
    refresh_all_rolling()
    refresh_defense_ratings()
    logger.info("Nightly ETL complete")


def _run_slate_quietly():
    try:
        from ml.predictor import run_slate_predictions
        run_slate_predictions()
        logger.info("Slate predictions updated")
    except Exception as e:
        logger.warning(f"Slate predictions skipped: {e}")


def prizepicks_fetch(label: str = ""):
    from etl.prizepicks_client import run_prizepicks_fetch
    logger.info(f"PrizePicks fetch ({label})")
    run_prizepicks_fetch()
    _run_slate_quietly()


def underdog_fetch(label: str = ""):
    from etl.underdog_client import run_underdog_fetch
    logger.info(f"Underdog fetch ({label})")
    try:
        run_underdog_fetch()
    except Exception as e:
        logger.warning(f"Underdog fetch error: {e}")
    try:
        from ml.predictor import _apply_agreement_filter
        _apply_agreement_filter()
    except Exception as e:
        logger.warning(f"Agreement filter failed: {e}")


def nightly_reconcile():
    from etl.results_reconciler import reconcile_date
    logger.info("Running results reconciliation")
    reconcile_date()



def weekly_roster_sync():
    """Sync team rosters from ESPN — picks up trades, signings, cuts."""
    logger.info("Weekly roster sync")
    from etl.espn_client import sync_teams_from_espn, sync_rosters_from_espn
    sync_teams_from_espn()
    result = sync_rosters_from_espn()
    logger.info(f"Roster sync done: {result}")


def weekly_retrain():
    logger.info("Weekly model retrain")
    from etl.espn_client import ingest_last_n_days
    from etl.rolling_stats import refresh_all_rolling
    from etl.defense_ratings import refresh_defense_ratings
    from ml.trainer import train_all
    from ml.predictor import run_slate_predictions
    ingest_last_n_days(n=7)
    refresh_all_rolling()
    refresh_defense_ratings()
    train_all()
    run_slate_predictions()


def _discord_notify(message: str):
    """Post a message to the configured Discord webhook. No-ops if URL not set."""
    webhook_url = os.getenv("DISCORD_WEBHOOK_URL")
    if not webhook_url:
        return
    try:
        import httpx
        httpx.post(webhook_url, json={"content": message}, timeout=10)
    except Exception as e:
        logger.warning(f"Discord notify failed: {e}")


def _write_staleness_status(status: str, age_hours):
    from db import get_conn
    value = status if age_hours is None else f"{status}:{age_hours:.1f}h"
    now   = datetime.utcnow().isoformat()
    with get_conn() as conn:
        conn.execute("""
            INSERT INTO system_status (key, value, updated_at) VALUES (?, ?, ?)
            ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at
        """, ("prizepicks_data_freshness", value, now))


def check_data_staleness():
    """
    Alert if prizepicks_lines hasn't been updated in > 18h.
    Fires hourly at :15 — catches a morning failure before evening games tip off.
    Notifies Discord on ok→stale transition and every 6h while stale.
    Writes system_status every cycle for the in-app banner.
    """
    from db import get_conn
    with get_conn() as conn:
        row = conn.execute(
            "SELECT MAX(fetched_at) AS last_fetch FROM prizepicks_lines"
        ).fetchone()

    last_fetch = row["last_fetch"] if row else None
    if not last_fetch:
        msg = "⚠️ WNBA Pick'em: prizepicks_lines is empty — no lines ever fetched."
        logger.error(msg)
        _discord_notify(msg)
        _write_staleness_status("empty", None)
        return

    try:
        last_dt   = datetime.fromisoformat(str(last_fetch).replace("Z", "+00:00"))
        now_utc   = datetime.utcnow().replace(tzinfo=last_dt.tzinfo)
        age_hours = (now_utc - last_dt).total_seconds() / 3600
    except Exception as e:
        logger.warning(f"Staleness check: could not parse fetched_at '{last_fetch}': {e}")
        return

    if age_hours > 18:
        msg = (
            f"⚠️ WNBA Pick'em: PrizePicks lines stale — "
            f"last fetch {age_hours:.0f}h ago. Check cookie / rate-limit status."
        )
        logger.error(msg)
        # Only ping on ok→stale transition or every 6h while stale to avoid spam
        with get_conn() as conn:
            prev = conn.execute(
                "SELECT value FROM system_status WHERE key='prizepicks_data_freshness'"
            ).fetchone()
        prev_stale = prev and str(prev["value"]).startswith("stale")
        if not prev_stale or int(age_hours) % 6 == 0:
            _discord_notify(msg)
        _write_staleness_status("stale", age_hours)
    else:
        logger.info(f"Data freshness OK: last fetch {age_hours:.1f}h ago")
        _write_staleness_status("ok", age_hours)


FREEZE_DATE = "2026-06-10"   # model freeze — running totals start here
BREAKEVEN   = 54.2           # 2-pick power play per-leg breakeven %


def nightly_report_card():
    """
    Posts a per-stat scorecard to Discord after the 2:30am reconcile.
    Live picks only (no backtest), split by trusted tiers vs WATCH,
    plus running totals since the model freeze.
    """
    from db import get_conn
    from datetime import date, timedelta

    yesterday = (date.today() - timedelta(days=1)).isoformat()

    with get_conn() as conn:
        # Last night — per stat, per odds_type, trusted tiers only
        daily = conn.execute("""
            SELECT stat_type,
                   COALESCE(odds_type, 'unknown')                       AS odds_type,
                   SUM(result='HIT')                                    AS hits,
                   SUM(result='MISS')                                   AS misses,
                   ROUND(AVG(model_direction='OVER')*100, 0)            AS pred_over_pct,
                   ROUND(AVG(actual_stat > line_score)*100, 0)          AS actual_over_pct
            FROM pick_results
            WHERE source='live' AND date(settled_at) >= ?
              AND (tier IS NULL OR tier != 'WATCH')
            GROUP BY stat_type, odds_type
            ORDER BY odds_type, stat_type
        """, (yesterday,)).fetchall()

        # Last night, WATCH tier
        watch = conn.execute("""
            SELECT SUM(result='HIT') AS hits, SUM(result='MISS') AS misses,
                   ROUND(AVG(model_prob)*100, 0) AS claimed_prob
            FROM pick_results
            WHERE source='live' AND date(settled_at) >= ? AND tier = 'WATCH'
        """, (yesterday,)).fetchone()

        # Running totals since freeze — standard only (clean evidence)
        total_std = conn.execute("""
            SELECT SUM(result='HIT') AS hits, SUM(result='MISS') AS misses
            FROM pick_results
            WHERE source='live' AND date(settled_at) >= ?
              AND (tier IS NULL OR tier != 'WATCH')
              AND COALESCE(odds_type, 'unknown') = 'standard'
        """, (FREEZE_DATE,)).fetchone()

        # Running totals since freeze — goblin/demon (calibration reference)
        total_promo = conn.execute("""
            SELECT SUM(result='HIT') AS hits, SUM(result='MISS') AS misses
            FROM pick_results
            WHERE source='live' AND date(settled_at) >= ?
              AND COALESCE(odds_type, 'unknown') IN ('goblin', 'demon')
        """, (FREEZE_DATE,)).fetchone()

    if not daily and not (total_std and total_std["hits"]):
        _discord_notify(f"📊 Report Card {yesterday}: no settled picks.")
        return

    lines = [f"📊 WNBA Report Card — {yesterday}"]

    # Group daily rows by odds_type for display
    from itertools import groupby
    sorted_daily = sorted(daily, key=lambda r: (r["odds_type"] or "unknown", r["stat_type"]))
    for ot, group_rows in groupby(sorted_daily, key=lambda r: r["odds_type"] or "unknown"):
        section_lines = []
        for r in group_rows:
            n = (r["hits"] or 0) + (r["misses"] or 0)
            if n == 0:
                continue
            wp = 100 * (r["hits"] or 0) / n
            section_lines.append(
                f"  {r['stat_type']}: {r['hits']}-{r['misses']} ({wp:.0f}%) | "
                f"pred OVER {r['pred_over_pct'] or 0:.0f}% vs actual {r['actual_over_pct'] or 0:.0f}%"
            )
        if section_lines:
            label = {"standard": "STANDARD", "goblin": "GOBLIN", "demon": "DEMON"}.get(ot, "UNKNOWN")
            lines.append(f"── {label} ──")
            lines.extend(section_lines)

    if watch and ((watch["hits"] or 0) + (watch["misses"] or 0)) > 0:
        wn = (watch["hits"] or 0) + (watch["misses"] or 0)
        lines.append(
            f"WATCH: {watch['hits']}-{watch['misses']} "
            f"({100*(watch['hits'] or 0)/wn:.0f}%) — claimed avg prob {watch['claimed_prob'] or 0:.0f}%"
        )

    lines.append("─────────────")
    sn = (total_std["hits"] or 0) + (total_std["misses"] or 0)
    if sn:
        swp = 100 * (total_std["hits"] or 0) / sn
        flag = "✅" if swp >= BREAKEVEN else "❌"
        lines.append(f"Since freeze — STANDARD: {total_std['hits']}-{total_std['misses']} "
                     f"({swp:.1f}%) vs breakeven {BREAKEVEN}% {flag}")
    else:
        lines.append(f"Since freeze — STANDARD: no settled picks yet")

    # Freeze progress — counts down to each judgment milestone
    freeze_dt   = date.fromisoformat(FREEZE_DATE)
    days_frozen = (date.today() - freeze_dt).days
    CHECKPOINTS = [(50, "first directional read"), (150, "calibration check"), (300, "decision gate")]
    next_cp     = next(((n, label) for n, label in CHECKPOINTS if sn < n), None)
    if next_cp:
        lines.append(f"🧊 Freeze: day {days_frozen} · {sn}/{next_cp[0]} clean picks · next: {next_cp[1]} ({next_cp[0]-sn} to go)")
    else:
        lines.append(f"🧊 Freeze: day {days_frozen} · {sn} picks · all checkpoints cleared — model is judgeable now")

    pn = (total_promo["hits"] or 0) + (total_promo["misses"] or 0)
    if pn:
        pwp = 100 * (total_promo["hits"] or 0) / pn
        lines.append(f"Since freeze — GOBLIN/DEMON: {total_promo['hits']}-{total_promo['misses']} "
                     f"({pwp:.1f}%) — PrizePicks discount reference")

    _discord_notify("\n".join(lines))


def weekly_backup():
    """SQLite backup — copy the DB file to /data/backups/."""
    from db import DB_PATH
    backup_dir = os.getenv("BACKUP_DIR", "/data/backups")
    os.makedirs(backup_dir, exist_ok=True)
    ts       = datetime.utcnow().strftime("%Y%m%d_%H%M")
    out_path = os.path.join(backup_dir, f"wnba_pickem_{ts}.db")

    try:
        import shutil
        shutil.copy2(DB_PATH, out_path)
        size_mb = os.path.getsize(out_path) / 1_048_576
        logger.info(f"Backup written: {out_path} ({size_mb:.1f} MB)")
    except Exception as e:
        logger.error(f"Backup failed: {e}")
        return

    # Keep last 4 backups
    try:
        files = sorted(f for f in os.listdir(backup_dir) if f.endswith(".db"))
        for old in files[:-4]:
            os.remove(os.path.join(backup_dir, old))
            logger.info(f"Pruned old backup: {old}")
    except Exception as e:
        logger.warning(f"Backup pruning error: {e}")


# ── Boot pipeline ─────────────────────────────────────────────────────────────

def initial_historical_load():
    """
    Runs once on first deploy (or after a restart mid-load).
    Uses ingestion_progress row count as resume checkpoint.
    """
    from db import get_conn
    with get_conn() as conn:
        cur = conn.cursor()
        cur.execute("SELECT COUNT(*) AS n FROM ingestion_progress")
        ingested_dates = cur.fetchone()["n"]
        cur.execute("SELECT COUNT(*) AS n FROM player_logs")
        log_count = cur.fetchone()["n"]

    COMPLETE_THRESHOLD = 400  # 4 full WNBA seasons
    already_complete   = ingested_dates >= COMPLETE_THRESHOLD

    if already_complete:
        logger.info(f"Historical data complete: {ingested_dates} dates, {log_count} rows")
    else:
        logger.info(
            f"Starting historical load — {ingested_dates} dates done, {log_count} rows. "
            f"This takes 30–45 min on first run."
        )
        from etl.espn_client import ingest_three_seasons
        ingest_three_seasons(throttle=0.3)

    logger.info("Refreshing rolling stats...")
    from etl.rolling_stats import refresh_all_rolling
    refresh_all_rolling()

    logger.info("Refreshing defense ratings...")
    from etl.defense_ratings import refresh_defense_ratings
    refresh_defense_ratings()

    # Compute team stats from game scores (implied totals, drtg)
    logger.info("Computing team stats from game scores...")
    try:
        from etl.espn_client import compute_team_defense_ratings, update_game_implied_totals
        compute_team_defense_ratings()
        update_game_implied_totals()
    except Exception as e:
        logger.warning(f"Team stats computation skipped: {e}")

    # Sync rosters after historical load to mark old players inactive
    try:
        from etl.espn_client import sync_rosters_from_espn
        sync_rosters_from_espn()
    except Exception as e:
        logger.warning(f"Roster sync skipped: {e}")

    # Train models
    from ml.trainer import train_all, get_model_meta, STAT_COL_MAP
    models_ready = any(
        get_model_meta(st).get("cv_mae") for st in STAT_COL_MAP
    )
    if not models_ready or not already_complete:
        logger.info("Training ML models...")
        train_all()
    else:
        logger.info("Models already trained — skipping training")

    # Score today's slate
    try:
        from ml.predictor import run_slate_predictions
        run_slate_predictions()
    except Exception as e:
        logger.warning(f"Slate predictions skipped: {e}")

    with get_conn() as conn:
        cur = conn.cursor()
        cur.execute("SELECT COUNT(*) AS n FROM player_logs")
        final = cur.fetchone()["n"]
    logger.info(f"Boot complete — {final} player-game rows")


# ── Entry point ───────────────────────────────────────────────────────────────

def start_scheduler() -> BackgroundScheduler:
    scheduler = BackgroundScheduler(timezone="America/Los_Angeles")

    # Nightly maintenance
    scheduler.add_job(nightly_etl,       CronTrigger(hour=2,  minute=0),  id="nightly_etl",       replace_existing=True)
    scheduler.add_job(nightly_reconcile, CronTrigger(hour=2,  minute=30), id="nightly_reconcile", replace_existing=True)
    scheduler.add_job(nightly_report_card, CronTrigger(hour=3, minute=0), id="report_card",       replace_existing=True)

    # Market odds — fetch twice daily, divergence report 15min after afternoon fetch
    from etl.market_odds import run_market_fetch, divergence_summary_discord_today
    scheduler.add_job(run_market_fetch,                   CronTrigger(hour=9,  minute=30), id="market_fetch_am",  replace_existing=True)
    scheduler.add_job(run_market_fetch,                   CronTrigger(hour=14, minute=30), id="market_fetch_pm",  replace_existing=True)
    scheduler.add_job(divergence_summary_discord_today,   CronTrigger(hour=14, minute=45), id="divergence_report", replace_existing=True)

    # PrizePicks — fetch lines + update slate 4x per day ET
    for hour, label, job_id in [
        (9,  "9am",  "pp_0900"),
        (12, "12pm", "pp_1200"),
        (15, "3pm",  "pp_1500"),
        (18, "6pm",  "pp_1800"),
    ]:
        scheduler.add_job(
            prizepicks_fetch, CronTrigger(hour=hour, minute=0),
            id=job_id, replace_existing=True,
            kwargs={"label": label},
        )

    # Underdog — same schedule (uses stored token; no-ops gracefully if expired)
    for hour, label, job_id in [
        (9,  "9am",  "ud_0900"),
        (12, "12pm", "ud_1200"),
        (15, "3pm",  "ud_1500"),
        (18, "6pm",  "ud_1800"),
    ]:
        scheduler.add_job(
            underdog_fetch, CronTrigger(hour=hour, minute=15),
            id=job_id, replace_existing=True,
            kwargs={"label": label},
        )

    # Weekly maintenance
    scheduler.add_job(weekly_retrain,    CronTrigger(day_of_week="mon", hour=4, minute=0), id="weekly_retrain",  replace_existing=True)
    scheduler.add_job(weekly_roster_sync,CronTrigger(day_of_week="wed", hour=5, minute=0), id="weekly_roster",   replace_existing=True)
    scheduler.add_job(weekly_backup,     CronTrigger(day_of_week="sun", hour=3, minute=0), id="weekly_backup",   replace_existing=True)

    # Data freshness — hourly at :15, alerts Discord on stale lines
    scheduler.add_job(check_data_staleness, CronTrigger(minute=15), id="staleness_check", replace_existing=True)

    scheduler.start()
    logger.info("Background scheduler started")

    # Run boot pipeline in a one-shot job so it doesn't block startup
    import threading
    t = threading.Thread(target=_boot_pipeline, daemon=True)
    t.start()

    return scheduler


def _boot_pipeline():
    try:
        initial_historical_load()
    except Exception as e:
        logger.error(f"Boot pipeline error: {e}", exc_info=True)
