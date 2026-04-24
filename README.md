# WNBA Pick'em Prediction App

Full-stack player prop prediction platform for PrizePicks, Underdog, and Boom Fantasy.

## Stack

| Layer | Tech |
|-------|------|
| Frontend | React 18 + Vite + TailwindCSS + Recharts |
| Backend | Node.js / Express |
| ML Service | Python / FastAPI + scikit-learn |
| ETL | Python + APScheduler |
| Database | PostgreSQL 15 |
| Infra | Docker Compose |

## Quick Start

```bash
# 1. Copy env file
cp .env.example .env
# Fill in DATABASE_URL, THE_ODDS_API_KEY, PRIZEPICKS_COOKIE

# 2. Start all services
docker-compose up --build

# 3. Open the app
open http://localhost:5173
```

## Services

| Service | Port |
|---------|------|
| Frontend | 5173 (dev) / 80 (prod) |
| Backend API | 3001 |
| ML Service | 8000 |
| PostgreSQL | 5432 |

## Data Sources

| Source | Key Required | Notes |
|--------|-------------|-------|
| ESPN WNBA API | No | Public endpoints, no auth |
| The Odds API | Yes (free: 500 req/mo) | `THE_ODDS_API_KEY` |
| PrizePicks | Session cookie | Refresh daily via Settings page |

## Daily Workflow

1. Paste PrizePicks cookie in the Settings page each morning
2. **9am ET**: Scheduler auto-fetches the board → runs model edge computation
3. **12pm ET**: Second fetch captures line movements
4. Check the PrizePicks page for Elite/Solid picks
5. **2am ET** (next day): Results auto-settle from ESPN box scores

## ML Models

One `GradientBoostingClassifier` per stat type: `PTS`, `REB`, `AST`, `STL`, `BLK`, `3PM`, `PRA`

**Features per row:**
- Rolling L3/L5/L10 averages
- Season average + std dev
- Hit rate at current line
- Opponent DRTG + positional rank
- Home/away flag
- Back-to-back flag
- Pace factor
- Minutes/usage projection
- Vegas implied team total
- Line vs average delta

**Walk-forward cross-validation** — target AUC > 0.60 before deployment.

**Retrains:** Weekly (Monday 4am ET)

## Edge Tiers

| Tier | Edge |
|------|------|
| Elite | > 9% |
| Solid | 5–9% |
| Marginal | 3–5% |
| No Edge | < 3% (hidden by default) |

## API Endpoints

### Backend (port 3001)

```
GET  /api/predictions          # Today's prop board
POST /api/predictions/run      # Run single prediction
POST /api/predictions/run-slate # Run all today's props

GET  /api/prizepicks/board     # PrizePicks live edge board
GET  /api/prizepicks/status    # Cookie status
POST /api/prizepicks/cookie    # Update cookie

GET  /api/players              # Player list
GET  /api/players/:id          # Player profile + logs + rolling stats
GET  /api/players/:id/logs     # Last N game logs for a stat

GET  /api/games/today          # Today's games
GET  /api/games/model-health   # Rolling accuracy + Elite alert

GET  /api/tracker/summary      # Win rate by tier
GET  /api/tracker/auto         # Auto-tracked picks
GET  /api/tracker/calibration  # Model calibration data
GET  /api/tracker/pnl          # P&L time series

GET  /api/settings             # Bankroll/Kelly settings
PUT  /api/settings             # Update settings

GET  /api/health               # System status
```

### ML Service (port 8000)

```
POST /predict        # Single prediction
POST /run-slate      # All today's props (async)
POST /train          # Retrain models (async)
GET  /models         # Model status + AUC scores
```

## Database Schema

Core tables: `teams`, `players`, `games`, `player_logs`, `team_defense_ratings`,  
`player_rolling_stats`, `prop_lines`, `predictions`, `prizepicks_lines`,  
`prizepicks_edges`, `pick_results`, `clv_tracking`, `manual_picks`, `user_settings`, `system_status`

See `db/migrations/001_schema.sql` for full schema.

## ETL Schedule (ET)

| Job | Time | What |
|-----|------|------|
| Historical load | On first boot | 30 days of ESPN logs |
| Nightly ETL | 2:00am | Yesterday's box scores + rolling stats |
| Nightly reconcile | 2:30am | Settle yesterday's picks |
| Odds ingest | 8:30am | The Odds API props |
| PrizePicks AM | 9:00am | Morning board + edge compute |
| PrizePicks PM | 12:00pm | Midday line movement update |
| Model retrain | Monday 4am | Weekly retraining |

## Environment Variables

See `.env.example` for all required variables.
