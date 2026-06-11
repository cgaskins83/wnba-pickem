"""
WNBA Pick'em — SQLite schema.
Run directly (python schema.py) or imported and called via create_tables().
Safe to call on every deploy — all statements are CREATE TABLE IF NOT EXISTS.
"""
from db import get_conn


def create_tables():
    with get_conn() as conn:
        conn.executescript("""
-- ── Teams ──────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS teams (
  id            INTEGER PRIMARY KEY,
  espn_id       TEXT UNIQUE NOT NULL,
  name          TEXT NOT NULL,
  abbreviation  TEXT NOT NULL,
  created_at    TEXT DEFAULT (datetime('now'))
);

-- ── Players ────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS players (
  id            INTEGER PRIMARY KEY,
  espn_id       TEXT UNIQUE NOT NULL,
  name          TEXT NOT NULL,
  team_id       INTEGER REFERENCES teams(id),
  position      TEXT,
  jersey_number TEXT,
  status        TEXT DEFAULT 'ACTIVE',
  updated_at    TEXT DEFAULT (datetime('now')),
  created_at    TEXT DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_players_name ON players(name);
CREATE INDEX IF NOT EXISTS idx_players_team ON players(team_id);

-- ── Games ──────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS games (
  id                   INTEGER PRIMARY KEY,
  espn_id              TEXT UNIQUE NOT NULL,
  home_team_id         INTEGER REFERENCES teams(id),
  away_team_id         INTEGER REFERENCES teams(id),
  game_time            TEXT NOT NULL,
  season               INTEGER NOT NULL,
  season_type          TEXT DEFAULT 'regular',
  status               TEXT DEFAULT 'scheduled',
  home_score           INTEGER,
  away_score           INTEGER,
  pace                 REAL,
  home_implied_total   REAL,
  away_implied_total   REAL,
  is_blowout           INTEGER DEFAULT 0,
  created_at           TEXT DEFAULT (datetime('now')),
  updated_at           TEXT DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_games_time  ON games(game_time);
CREATE INDEX IF NOT EXISTS idx_games_teams ON games(home_team_id, away_team_id);

-- ── Player Game Logs ───────────────────────────────────────────
CREATE TABLE IF NOT EXISTS player_logs (
  id                INTEGER PRIMARY KEY,
  player_id         INTEGER REFERENCES players(id) NOT NULL,
  game_id           INTEGER REFERENCES games(id) NOT NULL,
  team_id           INTEGER REFERENCES teams(id),
  opponent_id       INTEGER REFERENCES teams(id),
  is_home           INTEGER,
  is_back_to_back   INTEGER DEFAULT 0,
  minutes           REAL,
  points            REAL,
  rebounds          REAL,
  assists           REAL,
  steals            REAL,
  blocks            REAL,
  threes_made       REAL,
  turnovers         REAL,
  fg_made           INTEGER,
  fg_attempted      INTEGER,
  ft_made           INTEGER,
  ft_attempted      INTEGER,
  plus_minus        REAL,
  usage_rate        REAL,
  pra               REAL,
  pr                REAL,
  pa                REAL,
  exclude_blowout   INTEGER DEFAULT 0,
  exclude_injury_out INTEGER DEFAULT 0,
  exclude_pace      INTEGER DEFAULT 0,
  created_at        TEXT DEFAULT (datetime('now')),
  UNIQUE(player_id, game_id)
);
CREATE INDEX IF NOT EXISTS idx_player_logs_player ON player_logs(player_id);
CREATE INDEX IF NOT EXISTS idx_player_logs_game   ON player_logs(game_id);

-- ── Team Defense Ratings ───────────────────────────────────────
CREATE TABLE IF NOT EXISTS team_defense_ratings (
  id              INTEGER PRIMARY KEY,
  team_id         INTEGER REFERENCES teams(id),
  season          INTEGER NOT NULL,
  as_of_date      TEXT NOT NULL,
  drtg            REAL,
  opp_pts_rank    INTEGER,
  opp_reb_rank    INTEGER,
  opp_ast_rank    INTEGER,
  opp_3pm_rank    INTEGER,
  opp_stl_rank    INTEGER,
  opp_blk_rank    INTEGER,
  pg_pts_allowed  REAL,
  sg_pts_allowed  REAL,
  sf_pts_allowed  REAL,
  pf_pts_allowed  REAL,
  c_pts_allowed   REAL,
  created_at      TEXT DEFAULT (datetime('now')),
  UNIQUE(team_id, season, as_of_date)
);

-- ── Player Rolling Stats ───────────────────────────────────────
CREATE TABLE IF NOT EXISTS player_rolling_stats (
  id               INTEGER PRIMARY KEY,
  player_id        INTEGER REFERENCES players(id),
  as_of_date       TEXT NOT NULL,
  stat_type        TEXT NOT NULL,
  l3_avg           REAL,
  l5_avg           REAL,
  l10_avg          REAL,
  season_avg       REAL,
  season_std       REAL,
  home_avg         REAL,
  away_avg         REAL,
  hit_rate_at_line REAL,
  line_used        REAL,
  games_played     INTEGER,
  created_at       TEXT DEFAULT (datetime('now')),
  UNIQUE(player_id, as_of_date, stat_type)
);
CREATE INDEX IF NOT EXISTS idx_rolling_player_stat ON player_rolling_stats(player_id, stat_type, as_of_date);

-- ── Prop Lines ─────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS prop_lines (
  id           INTEGER PRIMARY KEY,
  player_id    INTEGER REFERENCES players(id),
  game_id      INTEGER REFERENCES games(id),
  source       TEXT NOT NULL,
  stat_type    TEXT NOT NULL,
  line_score   REAL NOT NULL,
  over_odds    INTEGER,
  under_odds   INTEGER,
  fetched_at   TEXT DEFAULT (datetime('now')),
  closing_line REAL,
  clv_delta    REAL,
  created_at   TEXT DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_prop_lines_player ON prop_lines(player_id, stat_type, fetched_at);

-- ── Predictions ────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS predictions (
  id                INTEGER PRIMARY KEY,
  player_id         INTEGER REFERENCES players(id),
  game_id           INTEGER REFERENCES games(id),
  prop_line_id      INTEGER REFERENCES prop_lines(id),
  stat_type         TEXT NOT NULL,
  line_score        REAL NOT NULL,
  model_prob        REAL NOT NULL,
  edge_pct          REAL,
  confidence_tier   TEXT,
  kelly_full        REAL,
  kelly_half        REAL,
  kelly_quarter     REAL,
  ev_per_unit       REAL,
  model_direction   TEXT,
  model_version     TEXT,
  feature_json      TEXT,
  floor_pred        REAL,
  median_pred       REAL,
  ceiling_pred      REAL,
  mu                REAL,
  sigma             REAL,
  created_at        TEXT DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_predictions_player ON predictions(player_id, stat_type, created_at);
CREATE INDEX IF NOT EXISTS idx_predictions_game   ON predictions(game_id);
CREATE INDEX IF NOT EXISTS idx_predictions_tier   ON predictions(confidence_tier);

-- ── PrizePicks Lines ───────────────────────────────────────────
CREATE TABLE IF NOT EXISTS prizepicks_lines (
  id                   INTEGER PRIMARY KEY,
  player_id            INTEGER REFERENCES players(id),
  prizepicks_player_id TEXT,
  stat_type            TEXT NOT NULL,
  line_score           REAL NOT NULL,
  game_time            TEXT,
  game_id              INTEGER REFERENCES games(id),
  fetched_at           TEXT DEFAULT (datetime('now')),
  raw_json             TEXT
);
CREATE INDEX IF NOT EXISTS idx_pp_lines_player ON prizepicks_lines(player_id, stat_type, fetched_at);

-- ── PrizePicks Edges ───────────────────────────────────────────
CREATE TABLE IF NOT EXISTS prizepicks_edges (
  id                 INTEGER PRIMARY KEY,
  prizepicks_line_id INTEGER REFERENCES prizepicks_lines(id),
  player_id          INTEGER REFERENCES players(id),
  game_id            INTEGER REFERENCES games(id),
  stat_type          TEXT NOT NULL,
  line_score         REAL NOT NULL,
  model_prob         REAL,
  implied_prob       REAL DEFAULT 0.5,
  edge_pct           REAL,
  tier               TEXT,
  model_direction    TEXT,
  game_time          TEXT,
  created_at         TEXT DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_pp_edges_tier   ON prizepicks_edges(tier, created_at);
CREATE INDEX IF NOT EXISTS idx_pp_edges_player ON prizepicks_edges(player_id, stat_type);
CREATE UNIQUE INDEX IF NOT EXISTS idx_pp_edges_dedup ON prizepicks_edges(player_id, game_id, stat_type);

-- ── Pick Results ───────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS pick_results (
  id              INTEGER PRIMARY KEY,
  edge_id         INTEGER UNIQUE REFERENCES prizepicks_edges(id),
  player_id       INTEGER REFERENCES players(id),
  game_id         INTEGER REFERENCES games(id),
  stat_type       TEXT,
  line_score      REAL,
  actual_stat     REAL,
  model_direction TEXT,
  result          TEXT,
  edge_pct        REAL,
  tier            TEXT,
  model_prob      REAL,
  source          TEXT DEFAULT 'live',
  clv_delta       REAL,
  settled_at      TEXT DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_pick_results_tier   ON pick_results(tier, settled_at);
CREATE INDEX IF NOT EXISTS idx_pick_results_player ON pick_results(player_id, settled_at);

-- ── CLV Tracking ───────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS clv_tracking (
  id           INTEGER PRIMARY KEY,
  prop_line_id INTEGER REFERENCES prop_lines(id),
  pick_at_line REAL,
  closing_line REAL,
  clv_delta    REAL,
  direction    TEXT,
  is_sharp     INTEGER DEFAULT 0,
  created_at   TEXT DEFAULT (datetime('now'))
);

-- ── Manual Picks ───────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS manual_picks (
  id           INTEGER PRIMARY KEY,
  player_id    INTEGER REFERENCES players(id),
  stat_type    TEXT,
  line_score   REAL,
  direction    TEXT,
  platform     TEXT,
  stake        REAL,
  payout_mult  REAL DEFAULT 2.0,
  pick_date    TEXT NOT NULL,
  actual_stat  REAL,
  result       TEXT,
  notes        TEXT,
  created_at   TEXT DEFAULT (datetime('now'))
);

-- ── User Settings ──────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS user_settings (
  id               INTEGER PRIMARY KEY,
  bankroll         REAL DEFAULT 1000.0,
  kelly_fraction   REAL DEFAULT 0.25,
  alert_threshold  REAL DEFAULT 8.0,
  platforms        TEXT DEFAULT '["prizepicks"]',
  updated_at       TEXT DEFAULT (datetime('now'))
);

-- ── Underdog Lines ────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS underdog_lines (
  id                  INTEGER PRIMARY KEY,
  player_id           INTEGER REFERENCES players(id),
  underdog_player_id  TEXT,
  stat_type           TEXT NOT NULL,
  line_score          REAL NOT NULL,
  game_time           TEXT,
  game_id             INTEGER REFERENCES games(id),
  fetched_at          TEXT DEFAULT (datetime('now')),
  raw_json            TEXT
);
CREATE INDEX IF NOT EXISTS idx_ud_lines_player ON underdog_lines(player_id, stat_type, fetched_at);

-- ── Underdog Edges ─────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS underdog_edges (
  id                INTEGER PRIMARY KEY,
  underdog_line_id  INTEGER REFERENCES underdog_lines(id),
  player_id         INTEGER REFERENCES players(id),
  game_id           INTEGER REFERENCES games(id),
  stat_type         TEXT NOT NULL,
  line_score        REAL NOT NULL,
  model_prob        REAL,
  implied_prob      REAL DEFAULT 0.5,
  edge_pct          REAL,
  tier              TEXT,
  model_direction   TEXT,
  game_time         TEXT,
  created_at        TEXT DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_ud_edges_tier   ON underdog_edges(tier, created_at);
CREATE INDEX IF NOT EXISTS idx_ud_edges_player ON underdog_edges(player_id, stat_type);
CREATE UNIQUE INDEX IF NOT EXISTS idx_ud_edges_dedup ON underdog_edges(player_id, game_id, stat_type);

-- ── Suppressed Picks ──────────────────────────────────────────
-- Picks filtered out by the three-layer prediction pipeline.
-- Stores pre- and post-shrinkage values so audits can determine
-- which filter(s) did the most work over time.
CREATE TABLE IF NOT EXISTS suppressed_picks (
  id                  INTEGER PRIMARY KEY,
  player_id           INTEGER REFERENCES players(id),
  game_id             INTEGER REFERENCES games(id),
  stat_type           TEXT NOT NULL,
  line_score          REAL NOT NULL,
  suppression_reason  TEXT NOT NULL,  -- 'baseline_only', 'direction_disagreement', 'below_noise_floor', 'structural_no_signal', 'structural_underprice'
  mu_raw              REAL,           -- Tweedie mu before shrinkage
  median_raw          REAL,           -- q50 before shrinkage
  mu_blended          REAL,           -- Tweedie mu after shrinkage
  median_blended      REAL,           -- q50 after shrinkage
  n_season_games      INTEGER,
  shrink_weight       REAL,
  prob_over           REAL,
  model_direction     TEXT,
  created_at          TEXT DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_suppressed_reason ON suppressed_picks(suppression_reason, created_at);
CREATE INDEX IF NOT EXISTS idx_suppressed_player ON suppressed_picks(player_id, stat_type);

-- ── System Status ──────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS system_status (
  key        TEXT PRIMARY KEY,
  value      TEXT,
  updated_at TEXT DEFAULT (datetime('now'))
);

-- ── Ingestion Progress ─────────────────────────────────────────
CREATE TABLE IF NOT EXISTS ingestion_progress (
  date_str    TEXT PRIMARY KEY,
  season      INTEGER NOT NULL,
  ingested_at TEXT DEFAULT (datetime('now'))
);
""")

        # Column migrations — safe to run on every deploy
        for ddl in [
            "ALTER TABLE team_defense_ratings ADD COLUMN opp_stl_rank INTEGER",
            "ALTER TABLE team_defense_ratings ADD COLUMN opp_blk_rank INTEGER",
        ]:
            try:
                conn.execute(ddl)
            except Exception:
                pass  # column already exists

        # Seed default rows (safe to run multiple times)
        conn.execute("""
            INSERT OR IGNORE INTO user_settings (id) VALUES (1)
        """)
        for key in ('prizepicks_cookie_status', 'last_etl_run', 'last_pp_fetch',
                    'last_model_retrain', 'last_results_reconcile',
                    'underdog_cookie_status', 'last_ud_fetch'):
            conn.execute(
                "INSERT OR IGNORE INTO system_status (key, value) VALUES (?, NULL)",
                (key,)
            )

        # Seed the 12 established teams with verified ESPN IDs.
        # 2025 expansion teams (Golden State Valkyries, Portland Fire, Toronto)
        # are intentionally omitted — sync_teams_from_espn() adds them on
        # startup with the correct ESPN IDs pulled live from the API.
        teams = [
            ('4',  'Atlanta Dream',      'ATL'),
            ('5',  'Chicago Sky',        'CHI'),
            ('6',  'Connecticut Sun',    'CON'),
            ('3',  'Dallas Wings',       'DAL'),
            ('8',  'Indiana Fever',      'IND'),
            ('10', 'Las Vegas Aces',     'LV'),
            ('11', 'Los Angeles Sparks', 'LA'),
            ('14', 'Minnesota Lynx',     'MIN'),
            ('16', 'New York Liberty',   'NY'),
            ('17', 'Phoenix Mercury',    'PHX'),
            ('20', 'Seattle Storm',      'SEA'),
            ('19', 'Washington Mystics', 'WSH'),
        ]
        conn.executemany(
            "INSERT OR IGNORE INTO teams (espn_id, name, abbreviation) VALUES (?, ?, ?)",
            teams
        )

    # ── Migrations: add columns to existing tables ───────────────
    _migrations = [
        "ALTER TABLE predictions       ADD COLUMN floor_pred   REAL",
        "ALTER TABLE predictions       ADD COLUMN median_pred  REAL",
        "ALTER TABLE predictions       ADD COLUMN ceiling_pred REAL",
        "ALTER TABLE predictions       ADD COLUMN mu           REAL",
        "ALTER TABLE predictions       ADD COLUMN sigma        REAL",
        "ALTER TABLE pick_results      ADD COLUMN game_id      INTEGER",
        "ALTER TABLE pick_results      ADD COLUMN model_prob   REAL",
        "ALTER TABLE pick_results      ADD COLUMN source       TEXT DEFAULT 'live'",
        "ALTER TABLE prizepicks_lines  ADD COLUMN odds_type           TEXT DEFAULT 'standard'",
        "ALTER TABLE predictions       ADD COLUMN feature_completeness TEXT DEFAULT 'full'",
        "ALTER TABLE predictions       ADD COLUMN shrink_weight    REAL",
        "ALTER TABLE predictions       ADD COLUMN n_season_games   INTEGER",
        # Dedup guard for INSERT OR IGNORE in the prop_lines dual-write path
        "CREATE UNIQUE INDEX IF NOT EXISTS uq_prop_lines_player_game_stat_source ON prop_lines(player_id, game_id, stat_type, source)",
        "ALTER TABLE prizepicks_edges ADD COLUMN agreement_status TEXT DEFAULT 'unconfirmed'",
        "ALTER TABLE underdog_edges   ADD COLUMN agreement_status TEXT DEFAULT 'unconfirmed'",
        # ── Slate bet-logging tables ──────────────────────────────
        """
        CREATE TABLE IF NOT EXISTS slates (
          id           INTEGER PRIMARY KEY,
          name         TEXT NOT NULL,
          platform     TEXT NOT NULL DEFAULT 'prizepicks',
          date         TEXT NOT NULL,
          stake_total  REAL NOT NULL DEFAULT 0.0,
          payout_mult  REAL NOT NULL DEFAULT 3.0,
          result       TEXT NOT NULL DEFAULT 'pending',
          payout       REAL NOT NULL DEFAULT 0.0,
          created_at   TEXT DEFAULT (datetime('now'))
        )
        """,
        "CREATE INDEX IF NOT EXISTS idx_slates_date ON slates(date)",
        """
        CREATE TABLE IF NOT EXISTS slate_picks (
          id             INTEGER PRIMARY KEY,
          slate_id       INTEGER NOT NULL REFERENCES slates(id) ON DELETE CASCADE,
          player_id      INTEGER REFERENCES players(id),
          game_id        INTEGER REFERENCES games(id),
          stat_type      TEXT NOT NULL,
          line_score     REAL NOT NULL,
          direction      TEXT NOT NULL,
          stake          REAL NOT NULL DEFAULT 0.0,
          actual_stat    REAL,
          result         TEXT NOT NULL DEFAULT 'pending',
          prediction_id  INTEGER REFERENCES predictions(id),
          created_at     TEXT DEFAULT (datetime('now'))
        )
        """,
        "CREATE INDEX IF NOT EXISTS idx_slate_picks_slate  ON slate_picks(slate_id)",
        "CREATE INDEX IF NOT EXISTS idx_slate_picks_player ON slate_picks(player_id, stat_type)",
        "CREATE INDEX IF NOT EXISTS idx_slate_picks_game   ON slate_picks(game_id)",
        # odds_type provenance: standard / goblin / demon / unknown
        # Backfill handled in sequence below — add columns first, populate after.
        "ALTER TABLE prizepicks_edges ADD COLUMN odds_type TEXT",
        "ALTER TABLE underdog_edges   ADD COLUMN odds_type TEXT",
        "ALTER TABLE pick_results     ADD COLUMN odds_type TEXT",
        # Phase 2: market odds from The Odds API
        """
        CREATE TABLE IF NOT EXISTS market_lines (
            id            INTEGER PRIMARY KEY,
            event_id      TEXT NOT NULL,
            commence_time TEXT,
            player_name   TEXT NOT NULL,
            player_id     INTEGER,
            stat_type     TEXT NOT NULL,
            book          TEXT NOT NULL,
            line_score    REAL NOT NULL,
            over_price    INTEGER,
            under_price   INTEGER,
            fetched_at    TEXT DEFAULT (datetime('now'))
        )
        """,
        "CREATE INDEX IF NOT EXISTS idx_market_lines_lookup ON market_lines(player_name, stat_type, fetched_at)",
    ]
    with get_conn() as conn:
        for stmt in _migrations:
            try:
                conn.execute(stmt)
            except Exception:
                pass  # column already exists — safe to ignore

    # ── Backfill odds_type provenance ────────────────────────────────
    # Step 1: prizepicks_edges ← prizepicks_lines via direct FK (unambiguous).
    # Rows where the FK is broken or prizepicks_line_id is NULL → 'unknown'.
    # Guard: WHERE NULL so this is a no-op on subsequent deploys.
    with get_conn() as conn:
        conn.execute("""
            UPDATE prizepicks_edges
            SET odds_type = COALESCE(
                (SELECT pl.odds_type FROM prizepicks_lines pl
                 WHERE pl.id = prizepicks_edges.prizepicks_line_id),
                'unknown'
            )
            WHERE odds_type IS NULL
        """)

    # Step 2: underdog_edges — scorcher/line-type field not captured by client;
    # label all as 'unknown' rather than assume 'standard'. TODO: parse
    # Underdog's equivalent of goblin (Scorcher) when/if needed, or remove
    # underdog_client.py + underdog_edges/underdog_lines entirely (dead path).
    with get_conn() as conn:
        conn.execute(
            "UPDATE underdog_edges SET odds_type = 'unknown' WHERE odds_type IS NULL"
        )

    # Step 3: pick_results ← prizepicks_edges.odds_type (now populated above).
    # Underdog and broken-chain rows fall through to 'unknown'.
    with get_conn() as conn:
        conn.execute("""
            UPDATE pick_results
            SET odds_type = COALESCE(
                (SELECT pe.odds_type FROM prizepicks_edges pe
                 WHERE pe.id = pick_results.edge_id),
                'unknown'
            )
            WHERE odds_type IS NULL
        """)

    # ── Data fix: deduplicate pick_results from pre-dedup-fix era ───
    # Before the prizepicks_lines dedup fix, each daily fetch appended
    # duplicate lines → duplicate edges → duplicate pick_results rows.
    # Keep only the lowest-id row per (player_id, game_id, stat_type, source).
    with get_conn() as conn:
        conn.execute("""
            DELETE FROM pick_results
            WHERE id NOT IN (
                SELECT MIN(id)
                FROM pick_results
                GROUP BY player_id, game_id, stat_type, source
            )
        """)

    # ── Data fix: deduplicate prizepicks_edges from pre-dedup-fix era ──
    # Duplicate lines → duplicate edges. Keep only the latest edge per
    # (player_id, game_id, stat_type) so reconciliation produces clean results.
    # Also wipe all live pick_results so they get re-settled cleanly against
    # the deduped edges on next reconcile-all call.
    with get_conn() as conn:
        dupes = conn.execute("""
            SELECT COUNT(*) FROM prizepicks_edges
            WHERE id NOT IN (
                SELECT MAX(id)
                FROM prizepicks_edges
                GROUP BY player_id, game_id, stat_type
            )
        """).fetchone()[0]
        if dupes:
            # Must wipe pick_results first — they FK-reference prizepicks_edges
            conn.execute("DELETE FROM pick_results WHERE source IN ('live', 'live_underdog')")
            conn.execute("""
                DELETE FROM prizepicks_edges
                WHERE id NOT IN (
                    SELECT MAX(id)
                    FROM prizepicks_edges
                    GROUP BY player_id, game_id, stat_type
                )
            """)
            print(f"[schema] Deduped {dupes} prizepicks_edges rows — pick_results wiped for re-reconciliation")
            print("[schema] Wiped live pick_results for re-reconciliation")

    # ── Backfill prop_lines from historical prizepicks_lines ─────
    # Runs on every deploy; INSERT OR IGNORE + UNIQUE index make it idempotent.
    # On first deploy after this ships: ~924 rows inserted.
    # On subsequent deploys: 0 rows (all already present).
    with get_conn() as conn:
        cur = conn.execute("""
            INSERT OR IGNORE INTO prop_lines (player_id, game_id, source, stat_type, line_score)
            SELECT DISTINCT pl.player_id, g.id, 'prizepicks', pl.stat_type, pl.line_score
            FROM prizepicks_lines pl
            JOIN player_logs plog ON plog.player_id = pl.player_id
            JOIN games g ON g.id = plog.game_id
              AND date(g.game_time) = date(pl.game_time)
              AND g.status = 'final'
        """)
        print(f"[schema] prop_lines backfill: {cur.rowcount} rows inserted")

    print("[schema] Tables created / verified OK")


if __name__ == "__main__":
    import sys, os
    sys.path.insert(0, os.path.dirname(__file__))
    create_tables()
