import { useQuery } from '@tanstack/react-query'
import { X } from 'lucide-react'
import {
  ResponsiveContainer, LineChart, Line, XAxis, YAxis,
  ReferenceLine, Tooltip, CartesianGrid
} from 'recharts'
import { api } from '../utils/api'
import { fmtStat, fmtDate, STAT_LABELS } from '../utils/format'
import clsx from 'clsx'

const STAT_TO_COL = {
  PTS: 'points', REB: 'rebounds', AST: 'assists',
  STL: 'steals', BLK: 'blocks', '3PM': 'threes_made', PRA: 'pra',
}

export default function PlayerDrawer({ playerId, statType, line, onClose }) {
  const { data: profile } = useQuery({
    queryKey: ['player', playerId],
    queryFn: () => api.getPlayer(playerId),
  })

  const { data: logs } = useQuery({
    queryKey: ['player-logs', playerId, statType],
    queryFn: () => api.getPlayerLogs(playerId, STAT_TO_COL[statType] || 'points', 10),
  })

  const chartData = logs
    ? [...logs].reverse().map((l, i) => ({
        game: i + 1,
        value: parseFloat(l.value || 0),
        label: fmtDate(l.game_time),
        opp: l.opp_abbr,
      }))
    : []

  // Hit rate in displayed logs (guard against empty array)
  const hitRate = logs && logs.length > 0
    ? (logs.filter(l => parseFloat(l.value || 0) >= line).length / logs.length * 100).toFixed(0)
    : null

  const rolling = profile?.rolling_stats?.filter(r => r.stat_type === statType) || []
  const latest = rolling[0]

  return (
    <div className="fixed inset-0 z-50 flex justify-end">
      <div className="absolute inset-0 bg-black/60" onClick={onClose} />
      <div className="relative bg-surface-800 border-l border-surface-600 w-full max-w-lg overflow-y-auto flex flex-col">
        {/* Header */}
        <div className="flex items-start justify-between p-5 border-b border-surface-600">
          <div>
            <h2 className="text-xl font-bold text-white">{profile?.player?.name}</h2>
            <div className="text-sm text-gray-400 mt-0.5">
              {profile?.player?.team_name} · {profile?.player?.position}
            </div>
          </div>
          <button onClick={onClose} className="btn-ghost p-1.5">
            <X size={18} />
          </button>
        </div>

        <div className="p-5 flex flex-col gap-5">
          {/* Sparkline */}
          <div>
            <div className="flex items-center justify-between mb-2">
              <span className="text-sm font-medium text-gray-300">
                Last 10 {STAT_LABELS[statType] || statType}
              </span>
              {hitRate && (
                <span className="text-xs font-mono text-gray-400">
                  Hit rate @ {fmtStat(line)}: <span className={clsx(
                    'font-bold', parseInt(hitRate) >= 60 ? 'text-emerald-400' : 'text-red-400'
                  )}>{hitRate}%</span>
                </span>
              )}
            </div>
            <div className="h-40">
              <ResponsiveContainer>
                <LineChart data={chartData}>
                  <CartesianGrid strokeDasharray="3 3" stroke="#1c2a47" />
                  <XAxis dataKey="label" tick={{ fill: '#6b7280', fontSize: 11 }} />
                  <YAxis tick={{ fill: '#6b7280', fontSize: 11 }} width={30} />
                  <Tooltip
                    contentStyle={{ background: '#0f1629', border: '1px solid #243558', borderRadius: 8 }}
                    labelStyle={{ color: '#9ca3af' }}
                    itemStyle={{ color: '#14b8a6' }}
                    formatter={(v, n, p) => [`${v} vs ${p.payload.opp}`, STAT_LABELS[statType]]}
                  />
                  <ReferenceLine y={line} stroke="#f59e0b" strokeDasharray="4 2" label={{ value: `Line: ${line}`, fill: '#f59e0b', fontSize: 11 }} />
                  <Line type="monotone" dataKey="value" stroke="#14b8a6" strokeWidth={2}
                    dot={{ fill: '#14b8a6', r: 3 }} activeDot={{ r: 5 }} />
                </LineChart>
              </ResponsiveContainer>
            </div>
          </div>

          {/* Rolling stats table */}
          {latest && (
            <div>
              <h3 className="text-sm font-medium text-gray-300 mb-2">Rolling Windows</h3>
              <div className="grid grid-cols-4 gap-2">
                {[['L3', latest.l3_avg], ['L5', latest.l5_avg], ['L10', latest.l10_avg], ['Szn', latest.season_avg]].map(([label, val]) => (
                  <div key={label} className="card-sm text-center">
                    <div className="text-xs text-gray-500">{label}</div>
                    <div className="font-mono font-bold text-white">{fmtStat(val)}</div>
                  </div>
                ))}
              </div>
              <div className="grid grid-cols-3 gap-2 mt-2">
                {[['Home', latest.home_avg], ['Away', latest.away_avg], ['Std Dev', latest.season_std]].map(([label, val]) => (
                  <div key={label} className="card-sm text-center">
                    <div className="text-xs text-gray-500">{label}</div>
                    <div className="font-mono font-bold text-white">{fmtStat(val)}</div>
                  </div>
                ))}
              </div>
            </div>
          )}

          {/* Recent game log table */}
          {logs && logs.length > 0 && (
            <div>
              <h3 className="text-sm font-medium text-gray-300 mb-2">Recent Games</h3>
              <div className="overflow-x-auto">
                <table className="w-full text-xs">
                  <thead>
                    <tr className="text-gray-500 border-b border-surface-600">
                      <th className="text-left py-1.5 pr-3">Date</th>
                      <th className="text-left py-1.5 pr-3">Opp</th>
                      <th className="text-right py-1.5 pr-3">Stat</th>
                      <th className="text-right py-1.5">Min</th>
                    </tr>
                  </thead>
                  <tbody>
                    {logs.map((log, i) => {
                      const hit = parseFloat(log.value || 0) >= line
                      return (
                        <tr key={i} className="border-b border-surface-700/50">
                          <td className="py-1.5 pr-3 text-gray-400">{fmtDate(log.game_time)}</td>
                          <td className="py-1.5 pr-3 text-gray-300">{log.opp_abbr}</td>
                          <td className={clsx('py-1.5 pr-3 text-right font-mono font-bold', hit ? 'text-emerald-400' : 'text-red-400')}>
                            {fmtStat(log.value)}
                          </td>
                          <td className="py-1.5 text-right text-gray-500">{fmtStat(log.minutes)}</td>
                        </tr>
                      )
                    })}
                  </tbody>
                </table>
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  )
}
