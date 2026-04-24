import { Router } from 'express';
import { query } from '../db.js';

const router = Router();

// GET /api/games/today
router.get('/today', async (req, res) => {
  try {
    const { rows } = await query(`
      SELECT g.*, ht.name AS home_name, ht.abbreviation AS home_abbr,
             at.name AS away_name, at.abbreviation AS away_abbr
      FROM games g
      JOIN teams ht ON ht.id = g.home_team_id
      JOIN teams at ON at.id = g.away_team_id
      WHERE DATE(g.game_time) = CURRENT_DATE
      ORDER BY g.game_time
    `);
    res.json(rows);
  } catch (err) {
    res.status(500).json({ error: err.message });
  }
});

// GET /api/games/schedule — upcoming games
router.get('/schedule', async (req, res) => {
  try {
    const { days = 7 } = req.query;
    const { rows } = await query(`
      SELECT g.*, ht.name AS home_name, ht.abbreviation AS home_abbr,
             at.name AS away_name, at.abbreviation AS away_abbr
      FROM games g
      JOIN teams ht ON ht.id = g.home_team_id
      JOIN teams at ON at.id = g.away_team_id
      WHERE g.game_time >= NOW()
        AND g.game_time <= NOW() + ($1 * INTERVAL '1 day')
      ORDER BY g.game_time
    `, [parseInt(days)]);
    res.json(rows);
  } catch (err) {
    res.status(500).json({ error: err.message });
  }
});

// GET /api/games/model-health — rolling accuracy metrics
router.get('/model-health', async (req, res) => {
  try {
    const [rolling7, rolling30, alert] = await Promise.all([
      query(`
        SELECT tier,
          COUNT(*) AS total,
          ROUND(AVG(CASE WHEN result = 'HIT' THEN 1.0 ELSE 0.0 END) * 100, 1) AS win_rate
        FROM pick_results
        WHERE settled_at >= NOW() - INTERVAL '7 days'
        GROUP BY tier
      `),
      query(`
        SELECT tier,
          COUNT(*) AS total,
          ROUND(AVG(CASE WHEN result = 'HIT' THEN 1.0 ELSE 0.0 END) * 100, 1) AS win_rate
        FROM pick_results
        WHERE settled_at >= NOW() - INTERVAL '30 days'
        GROUP BY tier
      `),
      // Rolling 20-pick Elite win rate alert check
      query(`
        SELECT ROUND(AVG(CASE WHEN result = 'HIT' THEN 1.0 ELSE 0.0 END) * 100, 1) AS elite_rolling_20
        FROM (
          SELECT result FROM pick_results
          WHERE tier = 'Elite'
          ORDER BY settled_at DESC LIMIT 20
        ) sub
      `),
    ]);

    const elite20 = parseFloat(alert.rows[0]?.elite_rolling_20 || 0);
    res.json({
      rolling_7d: rolling7.rows,
      rolling_30d: rolling30.rows,
      elite_20pick_rate: elite20,
      elite_alert: elite20 < 55 && alert.rows[0]?.elite_rolling_20 != null,
    });
  } catch (err) {
    res.status(500).json({ error: err.message });
  }
});

export default router;
