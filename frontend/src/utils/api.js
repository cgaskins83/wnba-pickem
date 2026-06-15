// In dev: proxied via Vite to localhost:8000 (see vite.config.js)
// In production (Render static site): VITE_API_URL = https://wnba-pickem-api.onrender.com
const BASE = import.meta.env.VITE_API_URL || ''

async function req(path, options = {}) {
  const r = await fetch(`${BASE}${path}`, {
    headers: { 'Content-Type': 'application/json', ...options.headers },
    ...options,
  })
  if (!r.ok) {
    const body = await r.json().catch(() => ({}))
    throw new Error(body.detail || body.error || `HTTP ${r.status}`)
  }
  return r.json()
}

export const api = {
  // Board / Predictions
  getPredictions: (params = {}) => req(`/api/predictions?${new URLSearchParams(params)}`),
  runSlate:       () => req('/api/predictions/run-slate', { method: 'POST' }),
  getModels:      () => req('/api/models'),
  trainSync:      () => req('/api/train', { method: 'POST' }),
  checkLine:      (body) => req('/api/predictions/predict', { method: 'POST', body: JSON.stringify(body) }),

  // PrizePicks
  getPPEdges:   (params = {}) => req(`/api/prizepicks/edges?${new URLSearchParams(params)}`),
  getPPStatus:  () => req('/api/prizepicks/cookie-status'),
  updateCookie: (cookie) => req('/api/prizepicks/cookie', {
    method: 'POST',
    body: JSON.stringify({ cookie }),
  }),
  fetchPrizePicks: () => req('/api/prizepicks/fetch', { method: 'POST' }),

  // Underdog Fantasy
  getUDEdges:       (params = {}) => req(`/api/underdog/edges?${new URLSearchParams(params)}`),
  getUDStatus:      () => req('/api/underdog/cookie-status'),
  updateUDToken:    (token) => req('/api/underdog/token', {
    method: 'POST',
    body: JSON.stringify({ token }),
  }),
  updateUDCreds:    (email, password) => req('/api/underdog/credentials', {
    method: 'POST',
    body: JSON.stringify({ email, password }),
  }),
  fetchUnderdog:    () => req('/api/underdog/fetch', { method: 'POST' }),
  syncScores:      () => req('/api/backtest/load-history', { method: 'POST' }),
  settleResults:   () => req('/api/backtest/reconcile', { method: 'POST' }),

  // Line checker
  getPlayerLineLadder: (id) => req(`/api/line-checker/player/${id}`),

  // Players
  getPlayers:    (params = {}) => req(`/api/players?${new URLSearchParams(params)}`),
  getPlayer:     (id) => req(`/api/players/${id}`),
  getPlayerLogs: (id, limit = 20) => req(`/api/players/${id}/logs?limit=${limit}`),
  getPlayerRolling: (id) => req(`/api/players/${id}/rolling`),

  // Games
  getTodayGames:  () => req('/api/games/today'),
  getGames:       (days = 7) => req(`/api/games?days=${days}`),
  syncSchedule:   (dateStr) => req(`/api/games/sync-schedule?date_str=${dateStr}`, { method: 'POST' }),

  // Tracker
  getTrackerSummary: () => req('/api/tracker/summary'),
  getPickResults:    (params = {}) => req(`/api/tracker/results?${new URLSearchParams(params)}`),
  getAutoPicks:      (params = {}) => req(`/api/tracker/results?${new URLSearchParams(params)}`),
  getManualPicks:    () => req('/api/tracker/manual-picks'),
  addManualPick:     (body) => req('/api/tracker/manual-picks', { method: 'POST', body: JSON.stringify(body) }),
  settleManualPick:  (id, body) => req(`/api/tracker/manual-picks/${id}`, { method: 'PATCH', body: JSON.stringify(body) }),
  getPnL:            () => req('/api/tracker/pnl'),
  getModelHealth:    () => req('/api/tracker/health'),
  getCalibration:    () => req('/api/tracker/calibration'),
  getCLVReport:      () => req('/api/tracker/clv'),

  // Coverage
  getCoverage: () => req('/api/coverage'),

  // PrizePicks (getPPBoard is an alias kept for backward compat)
  getPPBoard: (params = {}) => req(`/api/prizepicks/edges?${new URLSearchParams(params)}`),

  // Settings
  getSettings:    () => req('/api/settings'),
  updateSettings: (body) => req('/api/settings', { method: 'PATCH', body: JSON.stringify(body) }),
  getStatus:      () => req('/api/status'),

  // Health
  getHealth: () => req('/api/health'),

  // Slates (bet logging)
  getSlates:        (params = {}) => req(`/api/slates?${new URLSearchParams(params)}`),
  createSlate:      (body) => req('/api/slates', { method: 'POST', body: JSON.stringify(body) }),
  addPickToSlate:   (slateId, body) => req(`/api/slates/${slateId}/picks`, { method: 'POST', body: JSON.stringify(body) }),
  getWeeklySummary: () => req('/api/slates/weekly'),
}
