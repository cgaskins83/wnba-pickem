import { Router } from 'express';
import { query } from '../db.js';

const router = Router();

// GET /api/players — list with optional filters
router.get('/', async (req, res) => {
  try {
    const { team, position, status = 'ACTIVE' } = req.query;
    let q = `
      SELECT p.*, t.abbreviation AS team_abbr, t.name AS team_name
      FROM players p
      JOIN teams t ON t.id = p.team_id
      WHERE 1=1
    `;
    const params = [];
    if (status) { params.push(status); q += ` AND p.status = $${params.length}`; }
    if (team)   { params.push(team);   q += ` AND t.abbreviation = $${params.length}`; }
    if (position) { params.push(position); q += ` AND p.position = $${params.length}`; }
    q += ' ORDER BY p.name';
    const { rows } = await query(q, params);
    res.json(rows);
  } catch (err) {
    res.status(500).json({ error: err.message });
  }
});

// GET /api/players/:id — player profile with rolling stats + recent logs
router.get('/:id', async (req, res) => {
  try {
    const id = parseInt(req.params.id);

    const [playerRes, logsRes, rollingRes] = await Promise.all([
      query(`
        SELECT p.*, t.abbreviation AS team_abbr, t.name AS team_name
        FROM players p JOIN teams t ON t.id = p.team_id WHERE p.id = $1
      `, [id]),
      query(`
        SELECT pl.*, g.game_time, t.abbreviation AS opp_abbr
        FROM player_logs pl
        JOIN games g ON g.id = pl.game_id
        JOIN teams t ON t.id = pl.opponent_id
        WHERE pl.player_id = $1
          AND pl.exclude_blowout = FALSE
          AND pl.exclude_injury_out = FALSE
        ORDER BY g.game_time DESC
        LIMIT 10
      `, [id]),
      query(`
        SELECT * FROM player_rolling_stats
        WHERE player_id = $1
        ORDER BY as_of_date DESC, stat_type
      `, [id]),
    ]);

    if (!playerRes.rows.length) return res.status(404).json({ error: 'Player not found' });

    res.json({
      player: playerRes.rows[0],
      recent_logs: logsRes.rows,
      rolling_stats: rollingRes.rows,
    });
  } catch (err) {
    res.status(500).json({ error: err.message });
  }
});

// GET /api/players/:id/logs — last N games for a stat
router.get('/:id/logs', async (req, res) => {
  try {
    const id = parseInt(req.params.id);
    const { stat = 'points', n = 10 } = req.query;

    // Whitelist validated — the column name is never from user input directly
    const STAT_COL = {
      points: 'points', rebounds: 'rebounds', assists: 'assists',
      steals: 'steals', blocks: 'blocks', threes_made: 'threes_made',
      pra: 'pra', pr: 'pr', pa: 'pa',
    };
    const col = STAT_COL[stat];
    if (!col) return res.status(400).json({ error: 'Invalid stat' });

    const { rows } = await query(`
      SELECT pl.${col} AS value, g.game_time, t.abbreviation AS opp_abbr, pl.is_home,
             pl.minutes, pl.exclude_blowout, pl.exclude_injury_out
      FROM player_logs pl
      JOIN games g ON g.id = pl.game_id
      JOIN teams t ON t.id = pl.opponent_id
      WHERE pl.player_id = $1
      ORDER BY g.game_time DESC
      LIMIT $2
    `, [id, parseInt(n)]);
    res.json(rows);
  } catch (err) {
    res.status(500).json({ error: err.message });
  }
});

export default router;
