import { useQuery } from '@tanstack/react-query'
import { AlertTriangle, CheckCircle, Database } from 'lucide-react'
import clsx from 'clsx'
import {
  ResponsiveContainer, LineChart, Line, XAxis, YAxis,
  CartesianGrid, Tooltip, ReferenceLine
} from 'recharts'
import { api } from '../utils/api'
import { fmtDate, TIER_DISPLAY } from '../utils/format'

export default function ModelHealthPage() {
  const { data: health } = useQuery({ queryKey: ['model-health'], queryFn: api.getModelHealth })
  const { data: pnl } = useQuery({ queryKey: ['pnl'], queryFn: api.getPnL })
  const { data: coverage } = useQuery({ queryKey: ['coverage'], queryFn: api.getCoverage })

  const alertActive = health?.elite_alert

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between">
        <h1 className="text-2xl font-bold text-white">Model Health</h1>
        {alertActive ? (
          <div className="flex items-center gap-2 bg-red-900/30 border border-red-500/40 rounded-lg px-3 py-2 text-sm text-red-300">
            <AlertTriangle size={14} />
            Elite tier win rate below 55% over last 20 picks — model may need retraining
          </div>
        ) : health?.elite_20pick_rate ? (
          <div className="flex items-center gap-2 bg-emerald-900/20 border border-emerald-500/30 rounded-lg px-3 py-2 text-sm text-emerald-300">
            <CheckCircle size={14} />
            Elite 20-pick rate: {health.elite_20pick_rate}%
          </div>
        ) : null}
      </div>

      {/* Data Coverage */}
      {coverage && coverage.length > 0 && (
        <div className="card">
          <div className="flex items-center gap-2 mb-3">
            <Database size={15} className="text-brand-400" />
            <h3 className="text-sm font-semibold text-gray-300">Historical Data Coverage</h3>
          </div>
          <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
            {coverage.map(row => (
              <div key={row.season} className="card-sm text-center">
                <div className="text-xs text-gray-500 mb-1">{row.season} Season</div>
                <div className="font-mono font-bold text-white text-lg">
                  {parseInt(row.player_logs).toLocaleString()}
                </div>
                <div className="text-xs text-gray-500">player-games</div>
                <div className="text-xs text-gray-600 mt-1">
                  {row.games} games · {fmtDate(row.first_game + 'T00:00:00')}–{fmtDate(row.last_game + 'T00:00:00')}
                </div>
              </div>
            ))}
          </div>
          <div className="mt-3 text-xs text-gray-600">
            Total: {coverage.reduce((s, r) => s + parseInt(r.player_logs), 0).toLocaleString()} player-game rows across {coverage.reduce((s, r) => s + parseInt(r.games), 0)} games
          </div>
        </div>
      )}

      {/* Rolling 7 and 30 day tables */}
      <div className="grid sm:grid-cols-2 gap-4">
        <PerfTable title="Last 7 Days" rows={health?.rolling_7d || []} />
        <PerfTable title="Last 30 Days" rows={health?.rolling_30d || []} />
      </div>

      {/* Cumulative accuracy line chart */}
      {pnl && pnl.length > 0 && (
        <div className="card">
          <h3 className="text-sm font-semibold text-gray-300 mb-4">Cumulative Units (Season)</h3>
          <div className="h-56">
            <ResponsiveContainer>
              <LineChart data={pnl}>
                <CartesianGrid strokeDasharray="3 3" stroke="#1c2a47" />
                <XAxis dataKey="date" tick={{ fill: '#6b7280', fontSize: 10 }} />
                <YAxis tick={{ fill: '#6b7280', fontSize: 11 }} />
                <Tooltip contentStyle={{ background: '#0f1629', border: '1px solid #243558', borderRadius: 8 }} />
                <ReferenceLine y={0} stroke="#374151" />
                <Line type="monotone" dataKey="cumulative_units" stroke="#14b8a6" strokeWidth={2} dot={false} />
              </LineChart>
            </ResponsiveContainer>
          </div>
        </div>
      )}
    </div>
  )
}

function PerfTable({ title, rows }) {
  const tierOrder = { A: 1, B: 2, C: 3 }
  const sorted = [...rows].sort((a, b) => (tierOrder[a.tier] || 9) - (tierOrder[b.tier] || 9))

  return (
    <div className="card">
      <h3 className="text-sm font-semibold text-gray-300 mb-3">{title}</h3>
      {sorted.length === 0 ? (
        <div className="text-gray-600 text-sm text-center py-4">No data yet</div>
      ) : (
        <table className="w-full text-sm">
          <thead>
            <tr className="text-gray-500 border-b border-surface-600 text-left">
              <th className="pb-2 pr-4">Tier</th>
              <th className="pb-2 pr-4 text-right">Picks</th>
              <th className="pb-2 text-right">Win Rate</th>
            </tr>
          </thead>
          <tbody>
            {sorted.map(row => {
              const wr = parseFloat(row.win_rate || 0)
              return (
                <tr key={row.tier} className="border-b border-surface-700/50">
                  <td className="py-2 pr-4">
                    <span className={clsx('text-xs font-semibold',
                      row.tier === 'A' ? 'text-amber-400'
                      : row.tier === 'B' ? 'text-emerald-400'
                      : 'text-indigo-400'
                    )}>{TIER_DISPLAY[row.tier] || row.tier}</span>
                  </td>
                  <td className="py-2 pr-4 text-right font-mono text-gray-400">{row.total}</td>
                  <td className={clsx('py-2 text-right font-mono font-bold',
                    wr >= 60 ? 'text-emerald-400' : wr >= 50 ? 'text-gray-300' : 'text-red-400'
                  )}>{wr}%</td>
                </tr>
              )
            })}
          </tbody>
        </table>
      )}
    </div>
  )
}
