import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { Plus, Trash2, AlertTriangle } from 'lucide-react'
import clsx from 'clsx'
import { api } from '../utils/api'
import { fmtStat, fmtEdge, fmtProb, STAT_LABELS } from '../utils/format'

const PLATFORMS = ['PrizePicks', 'ParlayPlay', 'Chalkboard', 'Dabble', 'Other']

// Simple correlation warning: same team + same game
function detectCorrelations(picks) {
  const warnings = []
  for (let i = 0; i < picks.length; i++) {
    for (let j = i + 1; j < picks.length; j++) {
      if (picks[i].team_abbr === picks[j].team_abbr && picks[i].game_id === picks[j].game_id) {
        warnings.push(`${picks[i].player_name} & ${picks[j].player_name} are teammates — correlated picks`)
      }
      if (picks[i].opp_abbr === picks[j].opp_abbr && picks[i].game_id === picks[j].game_id) {
        warnings.push(`${picks[i].player_name} & ${picks[j].player_name} play in the same game`)
      }
    }
  }
  return warnings
}

export default function SlateBuilderPage() {
  const [platform, setPlatform] = useState('PrizePicks')
  const [slate, setSlate] = useState([])

  const { data: predictions } = useQuery({
    queryKey: ['predictions-slate'],
    queryFn: () => api.getPredictions({ tier: '' }),
  })

  const preds = (predictions || []).filter(p => !slate.find(s => s.id === p.id))
  const warnings = detectCorrelations(slate)

  const addPick = (pred) => setSlate(prev => [...prev, pred])
  const removePick = (id) => setSlate(prev => prev.filter(p => p.id !== id))

  const combinedProb = slate.reduce((acc, p) => acc * parseFloat(p.model_prob || 0.5), 1)

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between flex-wrap gap-3">
        <h1 className="text-2xl font-bold text-white">Slate Builder</h1>
        <div className="flex gap-1.5">
          {PLATFORMS.map(p => (
            <button
              key={p}
              onClick={() => setPlatform(p)}
              className={clsx('text-sm px-3 py-1.5 rounded-lg border transition-colors',
                platform === p
                  ? 'bg-brand-600/20 border-brand-500/50 text-brand-400'
                  : 'border-surface-600 text-gray-400 hover:text-gray-200'
              )}
            >
              {p}
            </button>
          ))}
        </div>
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        {/* Available picks */}
        <div className="space-y-3">
          <h2 className="text-sm font-semibold text-gray-400 uppercase tracking-wider">Available</h2>
          <div className="space-y-2 max-h-[60vh] overflow-y-auto pr-1">
            {preds.slice(0, 30).map(p => (
              <div key={p.id} className="card flex items-center justify-between gap-3">
                <div className="min-w-0">
                  <div className="font-medium text-white truncate">{p.player_name}</div>
                  <div className="text-xs text-gray-400">
                    {STAT_LABELS[p.stat_type] || p.stat_type} · {fmtStat(p.line_score)} · {p.model_direction}
                  </div>
                  <div className="text-xs text-emerald-400 font-mono">{fmtEdge(p.edge_pct)}</div>
                </div>
                <button
                  onClick={() => addPick(p)}
                  className="btn-primary text-xs px-2.5 py-1 shrink-0"
                >
                  <Plus size={12} />
                </button>
              </div>
            ))}
          </div>
        </div>

        {/* Slate */}
        <div className="space-y-3">
          <h2 className="text-sm font-semibold text-gray-400 uppercase tracking-wider">
            Your Slate ({slate.length} picks)
          </h2>

          {warnings.length > 0 && (
            <div className="bg-amber-900/20 border border-amber-500/30 rounded-lg p-3 space-y-1">
              {warnings.map((w, i) => (
                <div key={i} className="flex items-start gap-2 text-xs text-amber-300">
                  <AlertTriangle size={12} className="mt-0.5 shrink-0" />
                  {w}
                </div>
              ))}
            </div>
          )}

          {slate.length === 0 ? (
            <div className="text-gray-600 text-sm py-8 text-center border border-dashed border-surface-600 rounded-xl">
              Add picks from the left
            </div>
          ) : (
            <div className="space-y-2">
              {slate.map(p => (
                <div key={p.id} className="card flex items-center justify-between gap-3">
                  <div className="min-w-0">
                    <div className="font-medium text-white truncate">{p.player_name}</div>
                    <div className="text-xs text-gray-400">
                      {STAT_LABELS[p.stat_type]} · {fmtStat(p.line_score)} {p.model_direction}
                    </div>
                    <div className="text-xs font-mono">
                      <span className="text-emerald-400">{fmtEdge(p.edge_pct)}</span>
                      <span className="text-gray-500 ml-2">{fmtProb(p.model_prob)}</span>
                    </div>
                  </div>
                  <button onClick={() => removePick(p.id)} className="text-red-400 hover:text-red-300 p-1">
                    <Trash2 size={14} />
                  </button>
                </div>
              ))}
            </div>
          )}

          {slate.length >= 2 && (
            <div className="card bg-surface-700/50 text-center">
              <div className="text-xs text-gray-400">Combined Probability</div>
              <div className="font-mono text-2xl font-bold text-brand-400 mt-1">
                {(combinedProb * 100).toFixed(1)}%
              </div>
              <div className="text-xs text-gray-500 mt-1">{platform} · {slate.length} picks</div>
            </div>
          )}
        </div>
      </div>
    </div>
  )
}
