import { format, parseISO } from 'date-fns'

export const fmtProb = (p) => `${Math.round((p || 0) * 100)}%`
export const fmtEdge = (e) => e >= 0 ? `+${e?.toFixed(1)}%` : `${e?.toFixed(1)}%`
export const fmtStat = (v) => v != null ? Number(v).toFixed(1) : '—'
export const fmtDate = (d) => d ? format(parseISO(d), 'MMM d') : '—'
export const fmtTime = (d) => d ? format(parseISO(d), 'h:mm a') : '—'
export const fmtDateTime = (d) => d ? format(parseISO(d), 'MMM d h:mm a') : '—'

// Canonical tier labels are A / B / C / NONE throughout all services
// A = Play (strong edge ≥9%), B = Monitor (5–9%), C = Skip (3–5%)
export const TIER_DISPLAY = { A: 'Play', B: 'Monitor', C: 'Skip', NONE: 'No Edge' }

export const tierColor = (tier) => ({
  A: 'badge-a',
  B: 'badge-b',
  C: 'badge-c',
}[tier] || 'text-gray-600 border-gray-700 bg-gray-800/20 text-xs font-semibold px-2 py-0.5 rounded-full border')

export const tierBorderColor = (tier) => ({
  A: 'border-amber-500/40',
  B: 'border-emerald-500/40',
  C: 'border-indigo-500/40',
}[tier] || 'border-surface-600')

export const edgeColor = (edge) => {
  if (edge >= 9) return 'text-amber-400'
  if (edge >= 5) return 'text-emerald-400'
  if (edge >= 3) return 'text-indigo-400'
  return 'text-gray-500'
}

export const STAT_LABELS = {
  PTS: 'Points', REB: 'Rebounds', AST: 'Assists',
  STL: 'Steals', BLK: 'Blocks', '3PM': '3-Pointers',
  PRA: 'Pts+Reb+Ast', PR: 'Pts+Reb', PA: 'Pts+Ast',
}
