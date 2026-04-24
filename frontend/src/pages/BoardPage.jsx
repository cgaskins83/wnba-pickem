import { useState } from 'react'
import { useQuery, useMutation } from '@tanstack/react-query'
import { RefreshCw, Zap } from 'lucide-react'
import { api } from '../utils/api'
import PropCard from '../components/PropCard'
import { BoardFilterBar } from '../components/FilterBar'

export default function BoardPage() {
  const [filters, setFilters] = useState({})

  const { data: predictions, isLoading, refetch } = useQuery({
    queryKey: ['predictions', filters],
    queryFn: () => api.getPredictions(
      Object.fromEntries(Object.entries(filters).filter(([, v]) => v))
    ),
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

      {/* Today's games strip */}
      {games?.length > 0 && (
        <div className="flex gap-2 overflow-x-auto pb-1">
          {games.map(g => (
            <div key={g.id} className="card-sm shrink-0 text-xs text-center min-w-[120px]">
              <div className="font-medium text-white">{g.away_abbr} @ {g.home_abbr}</div>
              <div className="text-gray-500 mt-0.5">
                {new Date(g.game_time).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}
              </div>
            </div>
          ))}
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
