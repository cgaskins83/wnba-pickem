"""FastAPI ML service — predictions, training, health."""
import logging
from contextlib import asynccontextmanager
from typing import Optional

from fastapi import FastAPI, HTTPException, BackgroundTasks
from pydantic import BaseModel
from apscheduler.schedulers.background import BackgroundScheduler

from trainer import train_all
from predictor import predict_single, run_slate_predictions

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

scheduler = BackgroundScheduler()


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Weekly retrain: Monday 4am
    scheduler.add_job(train_all, "cron", day_of_week="mon", hour=4, id="weekly_retrain")
    scheduler.start()
    logger.info("Scheduler started")
    yield
    scheduler.shutdown()


app = FastAPI(title="WNBA Prediction Service", lifespan=lifespan)


class PredictRequest(BaseModel):
    player_id: int
    game_id: int
    stat_type: str
    line_score: float
    prop_line_id: Optional[int] = None
    store: bool = True


class TrainRequest(BaseModel):
    stat_types: Optional[list[str]] = None


@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/predict")
def predict(req: PredictRequest):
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
        logger.exception("Prediction error")
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/run-slate")
def run_slate(background_tasks: BackgroundTasks):
    background_tasks.add_task(run_slate_predictions)
    return {"status": "started", "message": "Slate predictions running in background"}


@app.post("/run-slate-sync")
def run_slate_sync():
    try:
        results = run_slate_predictions()
        return {"status": "complete", "predictions": len(results), "results": results}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/train")
def train(req: TrainRequest, background_tasks: BackgroundTasks):
    from trainer import train_model, STAT_COL_MAP
    stat_types = req.stat_types or list(STAT_COL_MAP.keys())
    background_tasks.add_task(_train_background, stat_types)
    return {"status": "started", "stat_types": stat_types}


def _train_background(stat_types: list):
    from trainer import train_model
    for st in stat_types:
        try:
            train_model(st)
        except Exception as e:
            logger.error(f"Training error for {st}: {e}")


@app.post("/train-sync")
def train_sync(req: TrainRequest):
    from trainer import train_model, STAT_COL_MAP
    stat_types = req.stat_types or list(STAT_COL_MAP.keys())
    results = {}
    for st in stat_types:
        try:
            results[st] = train_model(st)
        except Exception as e:
            results[st] = {"error": str(e)}
    return results


@app.get("/models")
def model_status():
    from trainer import get_model_meta, STAT_COL_MAP
    return {st: get_model_meta(st) for st in STAT_COL_MAP}
