import { Router } from 'express';
import { query } from '../db.js';

const router = Router();

// GET /api/prizepicks/board — today's edge board sorted by tier
router.get('/board', async (req, res) => {
  try {
    const { tier, stat_type, date } = req.query;
    const targetDate = date || new Date().toISOString().split('T')[0];

    const tierOrder = `CASE pe.tier
      WHEN 'Elite' THEN 1
      WHEN 'Solid' THEN 2
      WHEN 'Marginal' THEN 3
      ELSE 4 END`;

    let q = `
      SELECT pe.*, p.name AS player_name, p.position,
             t.abbreviation AS team_abbr, opp.abbreviation AS opp_abbr,
             pl.line_score AS pp_line, g.game_time
      FROM prizepicks_edges pe
      JOIN prizepicks_lines pl ON pl.id = pe.prizepicks_line_id
      JOIN players p ON p.id = pe.player_id
      JOIN teams t ON t.id = p.team_id
      LEFT JOIN games g ON g.id = pl.game_id
      LEFT JOIN teams opp ON opp.id = (
        CASE WHEN g.home_team_id = p.team_id THEN g.away_team_id ELSE g.home_team_id END
      )
      WHERE DATE(pe.created_at) = $1
        AND pe.tier != 'No Edge'
    `;
    const params = [targetDate];

    if (tier)      { params.push(tier);      q += ` AND pe.tier = $${params.length}`; }
    if (stat_type) { params.push(stat_type); q += ` AND pe.stat_type = $${params.length}`; }

    q += ` ORDER BY ${tierOrder}, pe.edge_pct DESC`;

    const { rows } = await query(q, params);
    res.json(rows);
  } catch (err) {
    res.status(500).json({ error: err.message });
  }
});

// GET /api/prizepicks/status — cookie status + last fetch time
router.get('/status', async (req, res) => {
  try {
    const { rows } = await query(`
      SELECT key, value, updated_at FROM system_status
      WHERE key IN ('prizepicks_cookie_status', 'last_pp_fetch')
    `);
    const status = {};
    rows.forEach(r => { status[r.key] = { value: r.value, updated_at: r.updated_at }; });
    res.json(status);
  } catch (err) {
    res.status(500).json({ error: err.message });
  }
});

// POST /api/prizepicks/cookie — update cookie from settings UI
router.post('/cookie', async (req, res) => {
  try {
    const { cookie } = req.body;
    if (!cookie || typeof cookie !== 'string' || cookie.length < 20) {
      return res.status(400).json({ error: 'Invalid cookie string' });
    }

    // Write to system_status as fallback (Render API update is handled in ETL)
    await query(`
      INSERT INTO system_status (key, value, updated_at) VALUES ($1, $2, NOW())
      ON CONFLICT (key) DO UPDATE SET value = $2, updated_at = NOW()
    `, ['prizepicks_cookie', cookie]);

    await query(`
      INSERT INTO system_status (key, value, updated_at) VALUES ($1, $2, NOW())
      ON CONFLICT (key) DO UPDATE SET value = $2, updated_at = NOW()
    `, ['prizepicks_cookie_status', 'active']);

    res.json({ ok: true, message: 'Cookie updated. Next fetch will use this cookie.' });
  } catch (err) {
    res.status(500).json({ error: err.message });
  }
});

// GET /api/prizepicks/lines — raw lines from today
router.get('/lines', async (req, res) => {
  try {
    const { rows } = await query(`
      SELECT pl.*, p.name AS player_name, t.abbreviation AS team_abbr
      FROM prizepicks_lines pl
      JOIN players p ON p.id = pl.player_id
      JOIN teams t ON t.id = p.team_id
      WHERE DATE(pl.fetched_at) = CURRENT_DATE
      ORDER BY pl.fetched_at DESC
    `);
    res.json(rows);
  } catch (err) {
    res.status(500).json({ error: err.message });
  }
});

export default router;
