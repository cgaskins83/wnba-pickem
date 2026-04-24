import { Router } from 'express';
import { query } from '../db.js';

const router = Router();

router.get('/', async (req, res) => {
  try {
    const { rows } = await query('SELECT * FROM user_settings LIMIT 1');
    res.json(rows[0] || {});
  } catch (err) {
    res.status(500).json({ error: err.message });
  }
});

router.put('/', async (req, res) => {
  try {
    const { bankroll, kelly_fraction, alert_threshold, platforms } = req.body;
    const { rows } = await query(`
      UPDATE user_settings
      SET bankroll = COALESCE($1, bankroll),
          kelly_fraction = COALESCE($2, kelly_fraction),
          alert_threshold = COALESCE($3, alert_threshold),
          platforms = COALESCE($4, platforms),
          updated_at = NOW()
      WHERE id = 1
      RETURNING *
    `, [bankroll, kelly_fraction, alert_threshold, platforms]);
    res.json(rows[0]);
  } catch (err) {
    res.status(500).json({ error: err.message });
  }
});

export default router;
