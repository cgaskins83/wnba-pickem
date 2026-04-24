// In dev: proxied via Vite to localhost:3001 (see vite.config.js)
// In production (Render static site): VITE_API_URL = https://wnba-pickem-backend.onrender.com
const BASE = import.meta.env.VITE_API_URL || ''

async function req(path, options = {}) {
  const r = await fetch(`${BASE}${path}`, {
    headers: { 'Content-Type': 'application/json', ...options.headers },
    ...options,
  })
  if (!r.ok) {
    const body = await r.json().catch(() => ({}))
    throw new Error(body.error || `HTTP ${r.status}`)
  }
  return r.json()
}

export const api = {
  // Board
  getPredictions: (params = {}) => req(`/api/predictions?${new URLSearchParams(params)}`),
  runSlate: () => req('/api/predictions/run-slate', { method: 'POST' }),

  // PrizePicks
  getPPBoard: (params = {}) => req(`/api/prizepicks/board?${new URLSearchParams(params)}`),
  getPPStatus: () => req('/api/prizepicks/status'),
  updateCookie: (cookie) => req('/api/prizepicks/cookie', {
    method: 'POST',
    body: JSON.stringify({ cookie }),
  }),

  // Players
  getPlayers: (params = {}) => req(`/api/players?${new URLSearchParams(params)}`),
  getPlayer: (id) => req(`/api/players/${id}`),
  getPlayerLogs: (id, stat, n = 10) => req(`/api/players/${id}/logs?stat=${stat}&n=${n}`),

  // Games
  getTodayGames: () => req('/api/games/today'),
  getSchedule: (days = 7) => req(`/api/games/schedule?days=${days}`),
  getModelHealth: () => req('/api/games/model-health'),

  // Tracker
  getTrackerSummary: () => req('/api/tracker/summary'),
  getAutoPicks: (params = {}) => req(`/api/tracker/auto?${new URLSearchParams(params)}`),
  getManualPicks: () => req('/api/tracker/manual'),
  addManualPick: (body) => req('/api/tracker/manual', { method: 'POST', body: JSON.stringify(body) }),
  settleManualPick: (id, actual_stat) => req(`/api/tracker/manual/${id}`, {
    method: 'PATCH',
    body: JSON.stringify({ actual_stat }),
  }),
  getCalibration: () => req('/api/tracker/calibration'),
  getPnL: () => req('/api/tracker/pnl'),

  // Settings
  getSettings: () => req('/api/settings'),
  updateSettings: (body) => req('/api/settings', { method: 'PUT', body: JSON.stringify(body) }),

  // Health
  getHealth: () => req('/api/health'),
  getCoverage: () => req('/api/health/coverage'),
}
