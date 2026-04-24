import { Router } from 'express';
import { query } from '../db.js';
import fetch from 'node-fetch';

const router = Router();
const ML_URL = process.env.ML_SERVICE_URL || 'http://localhost:8000';

// GET /api/predictions — today's board
router.get('/', async (req, res) => {
  try {
    const { stat_type, tier, team, position, date } = req.query;
    const targetDate = date || new Date().toISOString().split('T')[0];

    let q = `
      SELECT pr.*, p.name AS player_name, p.position, p.espn_id,
             t.abbreviation AS team_abbr, opp.abbreviation AS opp_abbr,
             g.game_time, g.home_team_id, g.away_team_id
      FROM predictions pr
      JOIN players p ON p.id = pr.player_id
      JOIN teams t ON t.id = p.team_id
      JOIN games g ON g.id = pr.game_id
      JOIN teams opp ON opp.id = (
        CASE WHEN g.home_team_id = p.team_id THEN g.away_team_id ELSE g.home_team_id END
      )
      WHERE DATE(g.game_time) = $1
    `;
    const params = [targetDate];

    if (stat_type) { params.push(stat_type); q += ` AND pr.stat_type = $${params.length}`; }
    if (tier)      { params.push(tier);      q += ` AND pr.confidence_tier = $${params.length}`; }
    if (team)      { params.push(team);      q += ` AND t.abbreviation = $${params.length}`; }
    if (position)  { params.push(position);  q += ` AND p.position = $${params.length}`; }

    q += ' ORDER BY pr.edge_pct DESC NULLS LAST, pr.model_prob DESC';

    const { rows } = await query(q, params);
    res.json(rows);
  } catch (err) {
    res.status(500).json({ error: err.message });
  }
});

// POST /api/predictions/run — trigger ML prediction for a specific player/game
router.post('/run', async (req, res) => {
  try {
    const { player_id, game_id, stat_type, line_score } = req.body;
    if (!player_id || !game_id || !stat_type || line_score == null) {
      return res.status(400).json({ error: 'Missing required fields' });
    }

    const mlRes = await fetch(`${ML_URL}/predict`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ player_id, game_id, stat_type, line_score }),
    });

    if (!mlRes.ok) {
      const err = await mlRes.text();
      return res.status(502).json({ error: 'ML service error', detail: err });
    }

    const prediction = await mlRes.json();
    res.json(prediction);
  } catch (err) {
    res.status(500).json({ error: err.message });
  }
});

// POST /api/predictions/run-slate — run all predictions for today's slate
router.post('/run-slate', async (req, res) => {
  try {
    const mlRes = await fetch(`${ML_URL}/run-slate`, { method: 'POST' });
    if (!mlRes.ok) {
      const err = await mlRes.text();
      return res.status(502).json({ error: 'ML service error', detail: err });
    }
    const result = await mlRes.json();
    res.json(result);
  } catch (err) {
    res.status(500).json({ error: err.message });
  }
});

// GET /api/predictions/:id — single prediction with feature breakdown
router.get('/:id', async (req, res) => {
  try {
    const { rows } = await query(`
      SELECT pr.*, p.name AS player_name, p.position,
             t.abbreviation AS team_abbr, opp.abbreviation AS opp_abbr,
             g.game_time
      FROM predictions pr
      JOIN players p ON p.id = pr.player_id
      JOIN teams t ON t.id = p.team_id
      JOIN games g ON g.id = pr.game_id
      JOIN teams opp ON opp.id = (
        CASE WHEN g.home_team_id = p.team_id THEN g.away_team_id ELSE g.home_team_id END
      )
      WHERE pr.id = $1
    `, [parseInt(req.params.id)]);

    if (!rows.length) return res.status(404).json({ error: 'Prediction not found' });
    res.json(rows[0]);
  } catch (err) {
    res.status(500).json({ error: err.message });
  }
});

export default router;
