import { Router } from 'express';
import { query } from '../db.js';

const router = Router();

// GET /api/tracker/summary — P&L, win rate, ROI by tier
router.get('/summary', async (req, res) => {
  try {
    const { rows } = await query(`
      SELECT
        tier,
        COUNT(*) AS total,
        SUM(CASE WHEN result = 'HIT' THEN 1 ELSE 0 END) AS hits,
        ROUND(AVG(CASE WHEN result = 'HIT' THEN 1.0 ELSE 0.0 END) * 100, 1) AS win_rate,
        ROUND(AVG(edge_pct), 2) AS avg_edge,
        ROUND(AVG(clv_delta), 2) AS avg_clv
      FROM pick_results
      GROUP BY tier
      ORDER BY CASE tier WHEN 'Elite' THEN 1 WHEN 'Solid' THEN 2 WHEN 'Marginal' THEN 3 ELSE 4 END
    `);
    res.json(rows);
  } catch (err) {
    res.status(500).json({ error: err.message });
  }
});

// GET /api/tracker/auto — auto-tracked picks from pick_results
router.get('/auto', async (req, res) => {
  try {
    const { tier, stat_type, limit = 50, offset = 0 } = req.query;
    let q = `
      SELECT pr.*, p.name AS player_name, t.abbreviation AS team_abbr
      FROM pick_results pr
      JOIN prizepicks_edges pe ON pe.id = pr.edge_id
      JOIN players p ON p.id = pr.player_id
      JOIN teams t ON t.id = p.team_id
      WHERE 1=1
    `;
    const params = [];
    if (tier)      { params.push(tier);      q += ` AND pr.tier = $${params.length}`; }
    if (stat_type) { params.push(stat_type); q += ` AND pr.stat_type = $${params.length}`; }
    params.push(parseInt(limit), parseInt(offset));
    q += ` ORDER BY pr.settled_at DESC LIMIT $${params.length - 1} OFFSET $${params.length}`;
    const { rows } = await query(q, params);
    res.json(rows);
  } catch (err) {
    res.status(500).json({ error: err.message });
  }
});

// GET /api/tracker/manual — manual picks
router.get('/manual', async (req, res) => {
  try {
    const { rows } = await query(`
      SELECT mp.*, p.name AS player_name, t.abbreviation AS team_abbr
      FROM manual_picks mp
      JOIN players p ON p.id = mp.player_id
      JOIN teams t ON t.id = p.team_id
      ORDER BY mp.pick_date DESC, mp.created_at DESC
    `);
    res.json(rows);
  } catch (err) {
    res.status(500).json({ error: err.message });
  }
});

// POST /api/tracker/manual — add manual pick
router.post('/manual', async (req, res) => {
  try {
    const { player_id, stat_type, line_score, direction, platform, stake, pick_date, notes } = req.body;
    const { rows } = await query(`
      INSERT INTO manual_picks (player_id, stat_type, line_score, direction, platform, stake, pick_date, notes)
      VALUES ($1, $2, $3, $4, $5, $6, $7, $8) RETURNING *
    `, [player_id, stat_type, line_score, direction, platform, stake, pick_date, notes]);
    res.status(201).json(rows[0]);
  } catch (err) {
    res.status(500).json({ error: err.message });
  }
});

// PATCH /api/tracker/manual/:id — settle manual pick
router.patch('/manual/:id', async (req, res) => {
  try {
    const { actual_stat } = req.body;
    const { rows } = await query(`
      UPDATE manual_picks
      SET actual_stat = $1,
          result = CASE WHEN
            (direction = 'OVER' AND $1 >= line_score) OR
            (direction = 'UNDER' AND $1 < line_score)
          THEN 'HIT' ELSE 'MISS' END
      WHERE id = $2
      RETURNING *
    `, [actual_stat, parseInt(req.params.id)]);
    if (!rows.length) return res.status(404).json({ error: 'Pick not found' });
    res.json(rows[0]);
  } catch (err) {
    res.status(500).json({ error: err.message });
  }
});

// GET /api/tracker/calibration — model calibration by probability bucket
router.get('/calibration', async (req, res) => {
  try {
    const { rows } = await query(`
      SELECT
        ROUND(pe.model_prob * 10) / 10 AS prob_bucket,
        COUNT(*) AS sample_size,
        ROUND(AVG(CASE WHEN pr.result = 'HIT' THEN 1.0 ELSE 0.0 END) * 100, 1) AS actual_hit_rate
      FROM pick_results pr
      JOIN prizepicks_edges pe ON pe.id = pr.edge_id
      WHERE pe.model_prob IS NOT NULL
      GROUP BY ROUND(pe.model_prob * 10) / 10
      HAVING COUNT(*) >= 5
      ORDER BY prob_bucket
    `);
    res.json(rows);
  } catch (err) {
    res.status(500).json({ error: err.message });
  }
});

// GET /api/tracker/pnl — cumulative P&L over time for chart
router.get('/pnl', async (req, res) => {
  try {
    const { rows } = await query(`
      SELECT
        DATE(settled_at) AS date,
        SUM(CASE WHEN result = 'HIT' THEN 1 ELSE -1 END) AS daily_units,
        COUNT(*) AS picks
      FROM pick_results
      GROUP BY DATE(settled_at)
      ORDER BY date
    `);
    // Compute cumulative
    let cumulative = 0;
    const result = rows.map(r => {
      cumulative += parseFloat(r.daily_units);
      return { ...r, cumulative_units: parseFloat(cumulative.toFixed(2)) };
    });
    res.json(result);
  } catch (err) {
    res.status(500).json({ error: err.message });
  }
});

export default router;
