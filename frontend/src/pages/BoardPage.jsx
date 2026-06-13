import { useState } from 'react'
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import { RefreshCw, Zap, ArrowUpDown, Calendar } from 'lucide-react'
import clsx from 'clsx'
import { api } from '../utils/api'
import PropCard from '../components/PropCard'
import { BoardFilterBar } from '../components/FilterBar'
import { fmtTime } from '../utils/format'

const SORT_OPTIONS = [
  { key: 'mkt_edge', label: 'Market' },
  { key: 'tier',     label: 'Tier' },
  { key: 'prob',     label: 'Prob' },
  { key: 'edge',     label: 'Model' },
  { key: 'ev',       label: 'EV' },
  { key: 'time',     label: 'Game Time' },
]

function sortPreds(preds, sortBy, sortDir) {
  return [...preds].sort((a, b) => {
    let av, bv
    if (sortBy === 'tier') {
      const rank = { A: 1, B: 2, C: 3 }
      av = rank[a.confidence_tier] ?? 4
      bv = rank[b.confidence_tier] ?? 4
    } else if (sortBy === 'prob') {
      av = parseFloat(a.model_prob ?? 0); bv = parseFloat(b.model_prob ?? 0)
    } else if (sortBy === 'edge') {
      av = parseFloat(a.edge_pct ?? 0); bv = parseFloat(b.edge_pct ?? 0)
    } else if (sortBy === 'mkt_edge') {
      const eff = r => (r.mkt_line_gap !== 0 && r.mkt_edge_at_pp != null)
        ? r.mkt_edge_at_pp
        : (r.mkt_edge ?? null)
      av = eff(a) ?? -Infinity
      bv = eff(b) ?? -Infinity
    } else if (sortBy === 'ev') {
      av = parseFloat(a.ev_per_unit ?? 0); bv = parseFloat(b.ev_per_unit ?? 0)
    } else if (sortBy === 'time') {
      av = new Date(a.game_time ?? 0); bv = new Date(b.game_time ?? 0)
    }
    if (av < bv) return sortDir === 'asc' ? -1 : 1
    if (av > bv) return sortDir === 'asc' ? 1 : -1
    return 0
  })
}

function localDateStr(d) {
  return `${d.getFullYear()}${String(d.getMonth() + 1).padStart(2, '0')}${String(d.getDate()).padStart(2, '0')}`
}
function dateOffsetStr(offset) {
  const d = new Date()
  d.setDate(d.getDate() + offset)
  return localDateStr(d)
}

export default function BoardPage() {
  const [filters, setFilters] = useState({})
  const [selectedGameId, setSelectedGameId] = useState(null)
  const [sortBy, setSortBy] = useState('mkt_edge')
  const [sortDir, setSortDir] = useState('desc')
  const queryClient = useQueryClient()

  function handleSort(key) {
    if (key === 'mkt_edge') { setSortBy('mkt_edge'); setSortDir('desc') }
    else if (sortBy === key) setSortDir(d => d === 'asc' ? 'desc' : 'asc')
    else { setSortBy(key); setSortDir(key === 'tier' || key === 'time' ? 'asc' : 'desc') }
  }

  const activeFilters = {
    ...Object.fromEntries(Object.entries(filters).filter(([, v]) => v)),
    ...(selectedGameId ? { game_id: selectedGameId } : {}),
  }

  const { data: predictions, isLoading, refetch } = useQuery({
    queryKey: ['predictions', activeFilters],
    queryFn: () => api.getPredictions(activeFilters),
    refetchInterval: 5 * 60_000,
  })

  const { data: settings } = useQuery({
    queryKey: ['settings'],
    queryFn: api.getSettings,
  })

  const { data: games } = useQuery({
    queryKey: ['today-games'],
    queryFn: api.getTodayGames,
  })

  const runSlate = useMutation({
    mutationFn: api.runSlate,
    onSuccess: () => refetch(),
  })

  const syncSchedule = useMutation({
    mutationFn: async () => {
      await Promise.all([
        api.syncSchedule(dateOffsetStr(-1)),
        api.syncSchedule(dateOffsetStr(0)),
        api.syncSchedule(dateOffsetStr(1)),
      ])
    },
    onSuccess: () => {
      setTimeout(() => {
        queryClient.invalidateQueries({ queryKey: ['today-games'] })
        queryClient.invalidateQueries({ queryKey: ['predictions'] })
      }, 15_000)
    },
  })

  const preds = sortPreds(predictions || [], sortBy, sortDir)
  const kellyFrac = parseFloat(settings?.kelly_fraction || 0.25)

  return (
    <div className="space-y-4">
      {/* Header */}
      <div className="flex items-center justify-between flex-wrap gap-3">
        <div>
          <h1 className="text-2xl font-bold text-white">Today's Board</h1>
          <div className="text-sm text-gray-400 mt-0.5">
            {games?.length || 0} games · {preds.length} props
            {selectedGameId && <span className="ml-1 text-brand-400">· filtered</span>}
          </div>
        </div>
        <div className="flex gap-2">
          <button
            onClick={() => runSlate.mutate()}
            disabled={runSlate.isPending}
            className="btn-primary flex items-center gap-1.5 text-sm"
          >
            <Zap size={14} />
            {runSlate.isPending ? 'Running...' : 'Run Slate'}
          </button>
          <button
            onClick={() => syncSchedule.mutate()}
            disabled={syncSchedule.isPending}
            title="Re-fetch today & tomorrow's games from ESPN (fixes rescheduled games)"
            className="btn-ghost flex items-center gap-1.5 text-sm"
          >
            <Calendar size={14} />
            {syncSchedule.isPending ? 'Syncing...' : syncSchedule.isSuccess ? 'Synced ✓' : 'Sync Schedule'}
          </button>
          <button onClick={() => refetch()} className="btn-ghost flex items-center gap-1.5 text-sm">
            <RefreshCw size={14} />
            Refresh
          </button>
        </div>
      </div>

      {/* Today's games strip — click to filter props by game */}
      {games?.length > 0 && (
        <div className="flex gap-2 overflow-x-auto pb-1">
          {games.map(g => {
            const isSelected = selectedGameId === g.id
            return (
              <button
                key={g.id}
                onClick={() => setSelectedGameId(isSelected ? null : g.id)}
                className={`shrink-0 text-xs text-center min-w-[120px] rounded-lg px-3 py-2 border transition-colors ${
                  isSelected
                    ? 'bg-brand-500/30 border-brand-400 text-brand-300 shadow-[0_0_10px_rgba(255,107,53,0.3)]'
                    : 'bg-surface-800 border-surface-700 text-gray-300 hover:border-brand-500'
                }`}
              >
                <div className="font-medium">{g.away_abbr} @ {g.home_abbr}</div>
                <div className={`mt-0.5 ${isSelected ? 'text-brand-300' : 'text-gray-500'}`}>
                  {fmtTime(g.game_time)}
                </div>
              </button>
            )
          })}
        </div>
      )}

      {/* Filters */}
      <BoardFilterBar filters={filters} onChange={setFilters} />

      {/* Sort */}
      <div className="flex items-center gap-1.5 flex-wrap">
        <ArrowUpDown size={13} className="text-gray-500 shrink-0" />
        {SORT_OPTIONS.map(opt => (
          <button
            key={opt.key}
            onClick={() => handleSort(opt.key)}
            className={clsx(
              'text-xs px-2.5 py-1 rounded-full border transition-colors',
              sortBy === opt.key
                ? 'bg-brand-500/20 border-brand-400 text-brand-400'
                : 'border-surface-600 text-gray-400 hover:border-gray-500'
            )}
          >
            {opt.label}{sortBy === opt.key ? (sortDir === 'asc' ? ' ↑' : ' ↓') : ''}
          </button>
        ))}
      </div>

      {/* Cards */}
      {isLoading ? (
        <div className="text-gray-500 text-sm py-8 text-center">Loading predictions...</div>
      ) : preds.length === 0 ? (
        <div className="text-gray-500 text-sm py-12 text-center">
          No predictions found. Use "Run Slate" to generate predictions for today's games.
        </div>
      ) : (
        <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
          {preds.map(p => (
            <PropCard
              key={p.id}
              pred={p}
              bankroll={parseFloat(settings?.bankroll || 1000)}
              kellyFrac={kellyFrac}
            />
          ))}
        </div>
      )}
    </div>
  )
}
