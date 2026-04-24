/**
 * Runs db/migrations/001_schema.sql on startup if tables don't exist yet.
 * Safe to call on every deploy — uses CREATE TABLE IF NOT EXISTS throughout.
 */
import { readFileSync } from 'fs';
import { fileURLToPath } from 'url';
import { dirname, join } from 'path';
import pool from './db.js';

const __dirname = dirname(fileURLToPath(import.meta.url));
// Walk up from backend/src → project root → db/migrations
const SCHEMA_PATH = join(__dirname, '../../db/migrations/001_schema.sql');

export async function runMigrations() {
  const client = await pool.connect();
  try {
    // Check if our core tables already exist
    const { rows } = await client.query(`
      SELECT COUNT(*) AS n FROM information_schema.tables
      WHERE table_schema = 'public' AND table_name = 'players'
    `);

    if (parseInt(rows[0].n) > 0) {
      console.log('[migrate] Schema already applied — skipping');
      return;
    }

    console.log('[migrate] Applying schema...');
    const sql = readFileSync(SCHEMA_PATH, 'utf8');
    await client.query(sql);
    console.log('[migrate] Schema applied successfully');
  } catch (err) {
    console.error('[migrate] Migration failed:', err.message);
    throw err;
  } finally {
    client.release();
  }
}
