"""
WNBA Pick'em — unified FastAPI service.
Handles backend API, ML predictions, and runs the ETL scheduler in-process.
Start with: uvicorn main:app --host 0.0.0.0 --port $PORT
"""
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from schema import create_tables
from routes import players, games, predictions, prizepicks, underdog, tracker, settings, health, calibration, optimizer, backtest, slates

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Ensure schema is up-to-date on every deploy
    create_tables()

    # Sync teams from ESPN on every startup — fixes seed ESPN IDs,
    # picks up expansion teams, runs fast (single HTTP call)
    try:
        from etl.espn_client import sync_teams_from_espn
        sync_teams_from_espn()
    except Exception as e:
        logger.warning(f"Team sync on startup failed (non-fatal): {e}")

    # Start background scheduler (ETL crons)
    from etl.scheduler import start_scheduler
    sched = start_scheduler()

    # Warm up agreement filter so board isn't blank on deploy
    try:
        from ml.predictor import _apply_agreement_filter
        _apply_agreement_filter()
    except Exception as e:
        logger.warning(f"Startup agreement filter failed (non-fatal): {e}")

    yield

    sched.shutdown(wait=False)


app = FastAPI(title="WNBA Pick'em API", lifespan=lifespan,
              docs_url=None, redoc_url=None, openapi_url=None)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(health.router,       prefix="/api")
app.include_router(players.router,      prefix="/api")
app.include_router(games.router,        prefix="/api")
app.include_router(predictions.router,  prefix="/api")
app.include_router(prizepicks.router,   prefix="/api")
app.include_router(underdog.router,     prefix="/api")
app.include_router(tracker.router,      prefix="/api")
app.include_router(settings.router,     prefix="/api")
app.include_router(calibration.router,  prefix="/api")
app.include_router(optimizer.router,    prefix="/api")
app.include_router(backtest.router,     prefix="/api")
app.include_router(slates.router,       prefix="/api")
