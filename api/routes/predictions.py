import logging
from typing import Optional
from fastapi import APIRouter, HTTPException, Query, BackgroundTasks
from pydantic import BaseModel
from db import get_conn

logger = logging.getLogger(__name__)

router = APIRouter()


class PredictRequest(BaseModel):
    player_id: int
    game_id: Optional[int] = None
    stat_type: str
    line_score: float
    prop_line_id: Optional[int] = None
    store: bool = True


@router.get("/predictions")
def list_predictions(
    tier: str = Query(None),
    stat_type: str = Query(None),
    game_id: int = Query(None),
    limit: int = Query(50, le=200),
):
    with get_conn() as conn:
        cur = conn.cursor()

        # Dedup: keep only the latest prediction per (player, stat, game)
        dedup_conditions = ["confidence_tier != 'NONE'"]
        inner_params = []
        if tier:
            dedup_conditions.append("confidence_tier = ?")
            inner_params.append(tier.upper())
        if stat_type:
            dedup_conditions.append("stat_type = ?")
            inner_params.append(stat_type.upper())
        if game_id:
            dedup_conditions.append("game_id = ?")
            inner_params.append(int(game_id))
        dedup_where = " AND ".join(dedup_conditions)

        params = inner_params + [limit]

        cur.execute(f"""
            SELECT pred.id, pred.player_id, pred.stat_type, pred.line_score,
                   pred.model_prob, pred.edge_pct, pred.confidence_tier,
                   pred.model_direction, pred.sigma,
                   pred.kelly_full, pred.kelly_half, pred.kelly_quarter,
                   pred.ev_per_unit, pred.model_version, pred.created_at,
                   p.name AS player_name, p.position,
                   t.abbreviation AS team_abbr,
                   COALESCE(g.game_time, pe.game_time) AS game_time,
                   CASE WHEN g.home_team_id = p.team_id THEN at2.abbreviation
                        WHEN g.away_team_id = p.team_id THEN ht.abbreviation
                   END AS opp_abbr,
                   CASE WHEN pred.game_id IS NULL THEN 'partial' ELSE 'full' END AS feature_completeness,
                   (SELECT l5_avg FROM player_rolling_stats
                    WHERE player_id = pred.player_id AND stat_type = pred.stat_type
                    ORDER BY as_of_date DESC LIMIT 1) AS l5_avg
            FROM predictions pred
            JOIN players p    ON p.id   = pred.player_id
            JOIN teams t      ON t.id   = p.team_id
            LEFT JOIN games g ON g.id   = pred.game_id
            LEFT JOIN teams ht  ON ht.id  = g.home_team_id
            LEFT JOIN teams at2 ON at2.id = g.away_team_id
            LEFT JOIN prizepicks_edges pe
                   ON pe.player_id = pred.player_id
                  AND pe.stat_type = pred.stat_type
                  AND ABS(pe.line_score - pred.line_score) < 0.01
                  AND date(pe.game_time) = date(pred.created_at)
            WHERE pred.id IN (
                SELECT MAX(id) FROM predictions
                WHERE {dedup_where}
                GROUP BY player_id, stat_type, game_id
            )
            AND COALESCE(g.game_time, pe.game_time) > datetime('now', '-3 hours')
            AND COALESCE(g.game_time, pe.game_time) < date('now', '+2 days') || 'T07:00:00'
            AND COALESCE(g.status, 'scheduled') != 'final'
            AND NOT EXISTS (
                SELECT 1 FROM prizepicks_lines pl
                WHERE pl.player_id = pred.player_id
                  AND pl.stat_type = pred.stat_type
                  AND ABS(pl.line_score - pred.line_score) < 0.01
                  AND pl.odds_type IN ('goblin', 'demon')
            )
            ORDER BY pred.edge_pct DESC
            LIMIT ?
        """, params)
        rows = cur.fetchall()

    # Attach market consensus where available (reuses devig logic from market_odds).
    # Gracefully degrades to predictions-only if market_lines is empty or unpopulated.
    try:
        from etl.market_odds import market_consensus
        result = []
        with get_conn() as conn2:
            for row in rows:
                d = dict(row)
                mc = market_consensus(d["player_name"], d["stat_type"], conn2)
                if mc:
                    p_over    = mc["p_over"]
                    best_side = "OVER" if p_over >= 0.5 else "UNDER"
                    best_prob = max(p_over, 1 - p_over)
                    d["mkt_line"]     = mc["line"]
                    d["mkt_side"]     = best_side
                    d["mkt_prob"]     = round(best_prob, 3)
                    d["mkt_edge"]     = round(best_prob - 0.542, 3)
                    d["mkt_books"]    = mc["books"]
                    d["mkt_line_gap"] = round(d["line_score"] - mc["line"], 1)
                    # Translate market prob to PP line when lines differ
                    sigma = d.get("sigma")
                    if sigma and sigma > 0 and d["mkt_line_gap"] != 0:
                        from scipy.stats import norm
                        p_clamped = min(max(mc["p_over"], 0.001), 0.999)
                        mu = mc["line"] + sigma * norm.ppf(p_clamped)
                        p_over_pp = float(norm.sf(d["line_score"], loc=mu, scale=sigma))
                        d["mkt_side_at_pp"]  = "OVER" if p_over_pp >= 0.5 else "UNDER"
                        d["mkt_prob_at_pp"]  = round(max(p_over_pp, 1 - p_over_pp), 3)
                        d["mkt_edge_at_pp"]  = round(max(p_over_pp, 1 - p_over_pp) - 0.542, 3)
                result.append(d)
        return result
    except Exception as e:
        logger.warning(f"Market consensus attach failed: {e}")
        return [dict(r) for r in rows]


@router.get("/line-checker/player/{player_id}")
def player_line_ladder(player_id: int):
    """Every current PrizePicks line for a player: model + market side by side."""
    from etl.market_odds import market_consensus
    from scipy.stats import norm as _norm

    with get_conn() as conn:
        rows = conn.execute("""
            SELECT pl.stat_type, pl.line_score, pl.odds_type,
                   pred.model_direction, pred.model_prob, pred.mu, pred.sigma,
                   pred.median_pred, pred.confidence_tier, pl.player_id,
                   p.name AS player_name
            FROM prizepicks_lines pl
            JOIN players p ON p.id = pl.player_id
            LEFT JOIN predictions pred
              ON pred.id = (
                  SELECT p2.id FROM predictions p2
                  WHERE p2.player_id = pl.player_id
                    AND p2.stat_type = pl.stat_type
                    AND ABS(p2.line_score - pl.line_score) < 0.01
                  ORDER BY p2.id DESC LIMIT 1
              )
            WHERE pl.player_id = ?
              AND pl.fetched_at >= (
                  SELECT datetime(MAX(fetched_at), '-2 minutes')
                  FROM prizepicks_lines WHERE player_id = pl.player_id
              )
            GROUP BY pl.stat_type, pl.line_score, pl.odds_type
            ORDER BY pl.stat_type, pl.line_score
        """, (player_id,)).fetchall()

        if not rows:
            return {"player_id": player_id, "player_name": None, "lines": []}

        mkt_cache = {}
        out = []
        for r in rows:
            d = dict(r)
            stat = d["stat_type"]
            if stat not in mkt_cache:
                mkt_cache[stat] = market_consensus(d["player_name"], stat, conn)
            mc = mkt_cache[stat]

            if mc:
                p_over = mc["p_over"]
                d["mkt_line"]     = mc["line"]
                d["mkt_books"]    = mc["books"]
                d["mkt_line_gap"] = round(d["line_score"] - mc["line"], 1)
                sigma = d.get("sigma")
                if sigma and sigma > 0 and d["mkt_line_gap"] != 0:
                    p_clamped = min(max(p_over, 0.001), 0.999)
                    mu = mc["line"] + _norm.ppf(p_clamped) * sigma
                    p_over_pp = float(_norm.sf(d["line_score"], loc=mu, scale=sigma))
                    d["mkt_side_at_pp"] = "OVER" if p_over_pp >= 0.5 else "UNDER"
                    d["mkt_prob_at_pp"] = round(max(p_over_pp, 1 - p_over_pp), 3)
                # else: no sigma or no gap — leave mkt_prob_at_pp absent so
                # the frontend shows raw market prob without the @PP suffix
                mkt_side = d.get("mkt_side_at_pp") or ("OVER" if p_over >= 0.5 else "UNDER")
                d["hasConflict"] = (d.get("model_direction") is not None
                                    and d["model_direction"] != mkt_side)
            out.append(d)

    return {"player_id": player_id, "player_name": rows[0]["player_name"], "lines": out}


@router.post("/predictions/predict")
def predict(req: PredictRequest):
    from ml.predictor import predict_single
    try:
        result = predict_single(
            player_id=req.player_id,
            game_id=req.game_id,
            stat_type=req.stat_type.upper(),
            line=req.line_score,
            prop_line_id=req.prop_line_id,
            store=req.store,
        )
        return result
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/predictions/run-slate")
def run_slate(background_tasks: BackgroundTasks):
    from ml.predictor import run_slate_predictions
    background_tasks.add_task(run_slate_predictions)
    return {"status": "started"}


@router.post("/predictions/run-slate-sync")
def run_slate_sync():
    from ml.predictor import run_slate_predictions
    try:
        results = run_slate_predictions()
        return {"status": "complete", "predictions": len(results)}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/models")
def model_status():
    from ml.trainer import get_model_meta, STAT_COL_MAP
    return {st: get_model_meta(st) for st in STAT_COL_MAP}


import threading
_training_lock = threading.Lock()
_training_active = False


def _run_train_all():
    global _training_active
    from ml.trainer import train_all
    import logging
    log = logging.getLogger(__name__)
    try:
        train_all()
    finally:
        _training_active = False
        log.info("Training complete — lock released")


@router.post("/train")
def train_bg(background_tasks: BackgroundTasks):
    global _training_active
    if _training_active:
        return {"status": "already_running", "message": "Training already in progress — wait for it to finish"}
    _training_active = True
    background_tasks.add_task(_run_train_all)
    return {"status": "started"}


@router.post("/train/{stat_type}")
def train_one(stat_type: str, background_tasks: BackgroundTasks):
    from ml.trainer import train_model, STAT_COL_MAP
    stat = stat_type.upper()
    if stat not in STAT_COL_MAP:
        raise HTTPException(status_code=400, detail=f"Unknown stat: {stat}. Valid: {list(STAT_COL_MAP)}")
    background_tasks.add_task(train_model, stat)
    return {"status": "started", "stat_type": stat}


@router.post("/train-sync")
def train_sync_blocking():
    from ml.trainer import train_all
    try:
        results = train_all()
        return results
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
