import { useState } from 'react'
import { useQuery, useMutation } from '@tanstack/react-query'
import { RefreshCw, Zap } from 'lucide-react'
import { api } from '../utils/api'
import PropCard from '../components/PropCard'
import { BoardFilterBar } from '../components/FilterBar'

export default function BoardPage() {
  const [filters, setFilters] = useState({})
  const [selectedGameId, setSelectedGameId] = useState(null)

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

  const preds = predictions || []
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
                    ? 'bg-brand-500 border-brand-400 text-white'
                    : 'bg-surface-800 border-surface-700 text-gray-300 hover:border-brand-500'
                }`}
              >
                <div className="font-medium">{g.away_abbr} @ {g.home_abbr}</div>
                <div className={`mt-0.5 ${isSelected ? 'text-brand-100' : 'text-gray-500'}`}>
                  {new Date(g.game_time + 'Z').toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}
                </div>
              </button>
            )
          })}
        </div>
      )}

      {/* Filters */}
      <BoardFilterBar filters={filters} onChange={setFilters} />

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
