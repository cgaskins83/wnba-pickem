import { Router } from 'express';
import { query } from '../db.js';

const router = Router();

router.get('/', async (req, res) => {
  try {
    const [statusRows, progressRow, logRow] = await Promise.all([
      query('SELECT key, value, updated_at FROM system_status'),
      query('SELECT COUNT(*) AS ingested_dates FROM ingestion_progress'),
      query('SELECT COUNT(*) AS player_logs FROM player_logs'),
    ]);
    const status = {};
    statusRows.rows.forEach(r => { status[r.key] = { value: r.value, updated_at: r.updated_at }; });
    res.json({
      ok: true,
      db: 'connected',
      status,
      data_coverage: {
        ingested_dates: parseInt(progressRow.rows[0].ingested_dates),
        player_logs: parseInt(logRow.rows[0].player_logs),
      },
    });
  } catch (err) {
    res.status(503).json({ ok: false, error: err.message });
  }
});

// GET /api/health/coverage — per-season game count
router.get('/coverage', async (req, res) => {
  try {
    const { rows } = await query(`
      SELECT g.season,
             COUNT(DISTINCT g.id)  AS games,
             COUNT(pl.id)           AS player_logs,
             MIN(g.game_time)::date AS first_game,
             MAX(g.game_time)::date AS last_game
      FROM games g
      LEFT JOIN player_logs pl ON pl.game_id = g.id
      WHERE g.status = 'final'
      GROUP BY g.season
      ORDER BY g.season
    `);
    res.json(rows);
  } catch (err) {
    res.status(500).json({ error: err.message });
  }
});

export default router;
