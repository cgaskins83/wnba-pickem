-- ============================================================
-- WNBA Pick'em Prediction App — Full Schema
-- ============================================================

CREATE EXTENSION IF NOT EXISTS "uuid-ossp";

-- ── Teams ──────────────────────────────────────────────────
CREATE TABLE teams (
  id            SERIAL PRIMARY KEY,
  espn_id       VARCHAR(20) UNIQUE NOT NULL,
  name          VARCHAR(100) NOT NULL,
  abbreviation  VARCHAR(10) NOT NULL,
  created_at    TIMESTAMP DEFAULT NOW()
);

-- ── Players ────────────────────────────────────────────────
CREATE TABLE players (
  id            SERIAL PRIMARY KEY,
  espn_id       VARCHAR(20) UNIQUE NOT NULL,
  name          VARCHAR(150) NOT NULL,
  team_id       INT REFERENCES teams(id),
  position      VARCHAR(20),
  jersey_number VARCHAR(5),
  status        VARCHAR(30) DEFAULT 'ACTIVE',  -- ACTIVE, INJURED, OUT
  updated_at    TIMESTAMP DEFAULT NOW(),
  created_at    TIMESTAMP DEFAULT NOW()
);

CREATE INDEX idx_players_name ON players(name);
CREATE INDEX idx_players_team ON players(team_id);

-- ── Games ──────────────────────────────────────────────────
CREATE TABLE games (
  id              SERIAL PRIMARY KEY,
  espn_id         VARCHAR(30) UNIQUE NOT NULL,
  home_team_id    INT REFERENCES teams(id),
  away_team_id    INT REFERENCES teams(id),
  game_time       TIMESTAMP NOT NULL,
  season          INT NOT NULL,
  season_type     VARCHAR(20) DEFAULT 'regular', -- regular, playoffs
  status          VARCHAR(20) DEFAULT 'scheduled', -- scheduled, in_progress, final
  home_score      INT,
  away_score      INT,
  pace            DECIMAL(6,2),  -- possessions per 40 min
  home_implied_total DECIMAL(5,2),
  away_implied_total DECIMAL(5,2),
  is_blowout      BOOLEAN DEFAULT FALSE,  -- margin > 20 in final quarter
  created_at      TIMESTAMP DEFAULT NOW(),
  updated_at      TIMESTAMP DEFAULT NOW()
);

CREATE INDEX idx_games_time ON games(game_time);
CREATE INDEX idx_games_teams ON games(home_team_id, away_team_id);

-- ── Player Game Logs ───────────────────────────────────────
CREATE TABLE player_logs (
  id              SERIAL PRIMARY KEY,
  player_id       INT REFERENCES players(id) NOT NULL,
  game_id         INT REFERENCES games(id) NOT NULL,
  team_id         INT REFERENCES teams(id),
  opponent_id     INT REFERENCES teams(id),
  is_home         BOOLEAN,
  is_back_to_back BOOLEAN DEFAULT FALSE,
  minutes         DECIMAL(5,2),
  points          DECIMAL(5,2),
  rebounds        DECIMAL(5,2),
  assists         DECIMAL(5,2),
  steals          DECIMAL(5,2),
  blocks          DECIMAL(5,2),
  threes_made     DECIMAL(5,2),
  turnovers       DECIMAL(5,2),
  fg_made         INT,
  fg_attempted    INT,
  ft_made         INT,
  ft_attempted    INT,
  plus_minus      DECIMAL(5,2),
  usage_rate      DECIMAL(5,4),  -- computed post-game
  -- Composite stats
  pra             DECIMAL(6,2) GENERATED ALWAYS AS (points + rebounds + assists) STORED,
  pr              DECIMAL(6,2) GENERATED ALWAYS AS (points + rebounds) STORED,
  pa              DECIMAL(6,2) GENERATED ALWAYS AS (points + assists) STORED,
  -- Exclusion flags
  exclude_blowout    BOOLEAN DEFAULT FALSE,
  exclude_injury_out BOOLEAN DEFAULT FALSE,  -- played < 10 min due to injury
  exclude_pace       BOOLEAN DEFAULT FALSE,  -- pace outlier > 2 std dev
  created_at      TIMESTAMP DEFAULT NOW(),
  UNIQUE(player_id, game_id)
);

CREATE INDEX idx_player_logs_player ON player_logs(player_id);
CREATE INDEX idx_player_logs_game ON player_logs(game_id);
CREATE INDEX idx_player_logs_date ON player_logs(player_id, game_id);

-- ── Team Defense Ratings ───────────────────────────────────
CREATE TABLE team_defense_ratings (
  id              SERIAL PRIMARY KEY,
  team_id         INT REFERENCES teams(id),
  season          INT NOT NULL,
  as_of_date      DATE NOT NULL,
  drtg            DECIMAL(6,2),  -- defensive rating (pts allowed per 100 poss)
  opp_pts_rank    INT,           -- rank 1=best defense
  opp_reb_rank    INT,
  opp_ast_rank    INT,
  opp_3pm_rank    INT,
  -- Positional defense ranks (1=allows fewest to that position)
  pg_pts_allowed  DECIMAL(5,2),
  sg_pts_allowed  DECIMAL(5,2),
  sf_pts_allowed  DECIMAL(5,2),
  pf_pts_allowed  DECIMAL(5,2),
  c_pts_allowed   DECIMAL(5,2),
  created_at      TIMESTAMP DEFAULT NOW(),
  UNIQUE(team_id, season, as_of_date)
);

-- ── Rolling Window Stats (pre-computed by ETL) ─────────────
CREATE TABLE player_rolling_stats (
  id              SERIAL PRIMARY KEY,
  player_id       INT REFERENCES players(id),
  as_of_date      DATE NOT NULL,
  stat_type       VARCHAR(20) NOT NULL,  -- PTS, REB, AST, PRA, STL, BLK, 3PM
  l3_avg          DECIMAL(6,3),
  l5_avg          DECIMAL(6,3),
  l10_avg         DECIMAL(6,3),
  season_avg      DECIMAL(6,3),
  season_std      DECIMAL(6,3),
  home_avg        DECIMAL(6,3),
  away_avg        DECIMAL(6,3),
  hit_rate_at_line DECIMAL(5,4),  -- populated when a line is provided
  line_used       DECIMAL(5,2),
  games_played    INT,
  created_at      TIMESTAMP DEFAULT NOW(),
  UNIQUE(player_id, as_of_date, stat_type)
);

CREATE INDEX idx_rolling_player_stat ON player_rolling_stats(player_id, stat_type, as_of_date DESC);

-- ── Prop Lines (from Odds API / PrizePicks) ────────────────
CREATE TABLE prop_lines (
  id              SERIAL PRIMARY KEY,
  player_id       INT REFERENCES players(id),
  game_id         INT REFERENCES games(id),
  source          VARCHAR(30) NOT NULL,  -- 'odds_api', 'prizepicks', 'underdog', 'boom'
  stat_type       VARCHAR(20) NOT NULL,
  line_score      DECIMAL(5,2) NOT NULL,
  over_odds       INT,   -- American odds e.g. -115
  under_odds      INT,
  fetched_at      TIMESTAMP DEFAULT NOW(),
  closing_line    DECIMAL(5,2),  -- populated after game closes
  clv_delta       DECIMAL(5,2),  -- closing_line - line_score
  created_at      TIMESTAMP DEFAULT NOW()
);

CREATE INDEX idx_prop_lines_player_stat ON prop_lines(player_id, stat_type, fetched_at DESC);
CREATE INDEX idx_prop_lines_game ON prop_lines(game_id);

-- ── ML Predictions ─────────────────────────────────────────
CREATE TABLE predictions (
  id              SERIAL PRIMARY KEY,
  player_id       INT REFERENCES players(id),
  game_id         INT REFERENCES games(id),
  prop_line_id    INT REFERENCES prop_lines(id),
  stat_type       VARCHAR(20) NOT NULL,
  line_score      DECIMAL(5,2) NOT NULL,
  model_prob      DECIMAL(5,4) NOT NULL,  -- 0.0000–1.0000
  edge_pct        DECIMAL(5,2),           -- (model_prob - implied_prob) * 100
  confidence_tier VARCHAR(10),            -- A, B, C
  kelly_full      DECIMAL(5,4),
  kelly_half      DECIMAL(5,4),
  kelly_quarter   DECIMAL(5,4),
  ev_per_unit     DECIMAL(6,4),
  model_direction VARCHAR(5),             -- OVER, UNDER
  model_version   VARCHAR(30),
  feature_json    JSONB,                  -- snapshot of features used
  created_at      TIMESTAMP DEFAULT NOW()
);

CREATE INDEX idx_predictions_player_stat ON predictions(player_id, stat_type, created_at DESC);
CREATE INDEX idx_predictions_game ON predictions(game_id);
CREATE INDEX idx_predictions_tier ON predictions(confidence_tier);

-- ── PrizePicks Lines ───────────────────────────────────────
CREATE TABLE prizepicks_lines (
  id              SERIAL PRIMARY KEY,
  player_id       INT REFERENCES players(id),
  prizepicks_player_id VARCHAR(50),
  stat_type       VARCHAR(20) NOT NULL,
  line_score      DECIMAL(5,2) NOT NULL,
  game_time       TIMESTAMP,
  game_id         INT REFERENCES games(id),
  fetched_at      TIMESTAMP DEFAULT NOW(),
  raw_json        JSONB
);

CREATE INDEX idx_pp_lines_player ON prizepicks_lines(player_id, stat_type, fetched_at DESC);

-- ── PrizePicks Edges ───────────────────────────────────────
CREATE TABLE prizepicks_edges (
  id                  SERIAL PRIMARY KEY,
  prizepicks_line_id  INT REFERENCES prizepicks_lines(id),
  player_id           INT REFERENCES players(id),
  game_id             INT REFERENCES games(id),   -- added for reliable join
  stat_type           VARCHAR(20) NOT NULL,
  line_score          DECIMAL(5,2) NOT NULL,
  model_prob          DECIMAL(5,4),
  implied_prob        DECIMAL(5,4) DEFAULT 0.5,
  edge_pct            DECIMAL(5,2),
  tier                VARCHAR(10),  -- A, B, C, NONE
  model_direction     VARCHAR(5),   -- OVER, UNDER
  game_time           TIMESTAMP,
  created_at          TIMESTAMP DEFAULT NOW()
);

CREATE INDEX idx_pp_edges_tier ON prizepicks_edges(tier, created_at DESC);
CREATE INDEX idx_pp_edges_player ON prizepicks_edges(player_id, stat_type);

-- ── Pick Results ───────────────────────────────────────────
CREATE TABLE pick_results (
  id              SERIAL PRIMARY KEY,
  edge_id         INT REFERENCES prizepicks_edges(id) UNIQUE,  -- prevents duplicate settlements
  player_id       INT REFERENCES players(id),
  stat_type       VARCHAR(20),
  line_score      DECIMAL(5,2),
  actual_stat     DECIMAL(5,2),
  model_direction VARCHAR(5),
  result          VARCHAR(4),    -- HIT, MISS
  edge_pct        DECIMAL(5,2),
  tier            VARCHAR(10),
  clv_delta       DECIMAL(5,2),
  settled_at      TIMESTAMP DEFAULT NOW()
);

CREATE INDEX idx_pick_results_tier ON pick_results(tier, settled_at DESC);
CREATE INDEX idx_pick_results_player ON pick_results(player_id, settled_at DESC);

-- ── CLV Tracking ───────────────────────────────────────────
CREATE TABLE clv_tracking (
  id              SERIAL PRIMARY KEY,
  prop_line_id    INT REFERENCES prop_lines(id),
  pick_at_line    DECIMAL(5,2),
  closing_line    DECIMAL(5,2),
  clv_delta       DECIMAL(5,2),
  direction       VARCHAR(5),
  is_sharp        BOOLEAN DEFAULT FALSE,  -- model edge > 8% + line moved our way
  created_at      TIMESTAMP DEFAULT NOW()
);

-- ── System Status ──────────────────────────────────────────
CREATE TABLE system_status (
  key         VARCHAR(50) PRIMARY KEY,
  value       TEXT,
  updated_at  TIMESTAMP DEFAULT NOW()
);

-- Seed initial status keys
INSERT INTO system_status (key, value) VALUES
  ('prizepicks_cookie_status', 'unknown'),
  ('last_etl_run', NULL),
  ('last_pp_fetch', NULL),
  ('last_model_retrain', NULL),
  ('last_results_reconcile', NULL);

-- ── Manual Picks (for tracker) ─────────────────────────────
CREATE TABLE manual_picks (
  id              SERIAL PRIMARY KEY,
  player_id       INT REFERENCES players(id),
  stat_type       VARCHAR(20),
  line_score      DECIMAL(5,2),
  direction       VARCHAR(5),
  platform        VARCHAR(30),
  stake           DECIMAL(8,2),
  payout_mult     DECIMAL(5,2) DEFAULT 2.0,
  pick_date       DATE NOT NULL,
  actual_stat     DECIMAL(5,2),
  result          VARCHAR(4),
  notes           TEXT,
  created_at      TIMESTAMP DEFAULT NOW()
);

-- ── Historical Ingest Progress ────────────────────────────
-- Tracks which game dates have been fully ingested so the
-- 3-season loader can resume after a crash without re-fetching.
CREATE TABLE IF NOT EXISTS ingestion_progress (
  date_str    VARCHAR(8) PRIMARY KEY,  -- YYYYMMDD
  season      INT NOT NULL,
  ingested_at TIMESTAMP DEFAULT NOW()
);

-- ── User Settings ──────────────────────────────────────────
CREATE TABLE user_settings (
  id              SERIAL PRIMARY KEY,
  bankroll        DECIMAL(10,2) DEFAULT 1000.00,
  kelly_fraction  DECIMAL(3,2) DEFAULT 0.25,  -- 0.25 = quarter Kelly
  alert_threshold DECIMAL(5,2) DEFAULT 8.0,   -- min edge % for alerts
  platforms       TEXT[] DEFAULT ARRAY['prizepicks'],
  updated_at      TIMESTAMP DEFAULT NOW()
);

INSERT INTO user_settings DEFAULT VALUES;
