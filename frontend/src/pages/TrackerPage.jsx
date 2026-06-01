import { useState } from 'react'
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import {
  ResponsiveContainer, LineChart, Line, XAxis, YAxis,
  CartesianGrid, Tooltip, ScatterChart, Scatter, ReferenceLine
} from 'recharts'
import clsx from 'clsx'
import { api } from '../utils/api'
import { fmtStat, fmtDate, STAT_LABELS, tierColor } from '../utils/format'

const TABS = ['Auto-Tracked', 'Manual', 'P&L', 'Calibration']

export default function TrackerPage() {
  const [tab, setTab] = useState('Auto-Tracked')

  const { data: summary } = useQuery({ queryKey: ['tracker-summary'], queryFn: api.getTrackerSummary })
  const { data: autoPicks } = useQuery({ queryKey: ['auto-picks'], queryFn: api.getAutoPicks })
  const { data: pnl } = useQuery({ queryKey: ['pnl'], queryFn: api.getPnL })
  const { data: calibration } = useQuery({ queryKey: ['calibration'], queryFn: api.getCalibration })
  const { data: manualPicks } = useQuery({ queryKey: ['manual-picks'], queryFn: api.getManualPicks })

  return (
    <div className="space-y-4">
      <h1 className="text-2xl font-bold text-white">Bet Tracker</h1>

      {/* Summary cards */}
      {summary && (
        <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
          {(summary.by_tier || []).map(row => (
            <div key={row.tier} className="card text-center">
              <div className={clsx('text-xs font-semibold px-2 py-0.5 rounded-full border inline-block mb-2', tierColor(row.tier))}>
                {row.tier || 'All'}
              </div>
              <div className="font-mono text-2xl font-bold text-white">{row.hit_rate_pct}%</div>
              <div className="text-xs text-gray-500 mt-0.5">{row.total} picks</div>
              <div className="text-xs text-gray-500">CLV: {row.avg_clv > 0 ? '+' : ''}{parseFloat(row.avg_clv || 0).toFixed(2)}</div>
            </div>
          ))}
        </div>
      )}

      {/* Tabs */}
      <div className="flex border-b border-surface-600 gap-4">
        {TABS.map(t => (
          <button key={t} onClick={() => setTab(t)}
            className={clsx('pb-2 text-sm font-medium transition-colors border-b-2 -mb-px',
              tab === t ? 'border-brand-500 text-brand-400 bg-brand-500/10' : 'border-transparent text-gray-400 hover:text-gray-200')}>
            {t}
          </button>
        ))}
      </div>

      {tab === 'Auto-Tracked' && (
        <AutoPicksTab picks={autoPicks || []} />
      )}

      {tab === 'Manual' && (
        <ManualTab picks={manualPicks || []} />
      )}

      {tab === 'P&L' && (
        <PnLTab data={pnl || []} />
      )}

      {tab === 'Calibration' && (
        <CalibrationTab data={calibration || []} />
      )}
    </div>
  )
}

function AutoPicksTab({ picks }) {
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-sm">
        <thead>
          <tr className="text-gray-500 border-b border-surface-600 text-left">
            <th className="pb-2 pr-4">Player</th>
            <th className="pb-2 pr-4">Stat</th>
            <th className="pb-2 pr-4 text-right">Line</th>
            <th className="pb-2 pr-4 text-right">Actual</th>
            <th className="pb-2 pr-4">Direction</th>
            <th className="pb-2 pr-4">Result</th>
            <th className="pb-2 pr-4 text-right">Edge</th>
            <th className="pb-2">Tier</th>
          </tr>
        </thead>
        <tbody>
          {picks.map(pick => (
            <tr key={pick.id} className="border-b border-surface-700/50">
              <td className="py-2 pr-4 font-medium text-white">{pick.player_name}</td>
              <td className="py-2 pr-4 text-gray-300">{STAT_LABELS[pick.stat_type] || pick.stat_type}</td>
              <td className="py-2 pr-4 text-right font-mono">{fmtStat(pick.line_score)}</td>
              <td className="py-2 pr-4 text-right font-mono">{fmtStat(pick.actual_stat)}</td>
              <td className="py-2 pr-4 text-gray-400 text-xs">{pick.model_direction}</td>
              <td className="py-2 pr-4">
                <span className={clsx('text-xs font-bold', pick.result === 'HIT' ? 'text-lime-400' : 'text-orange-400')}>
                  {pick.result}
                </span>
              </td>
              <td className="py-2 pr-4 text-right font-mono text-xs text-gray-400">
                {pick.edge_pct > 0 ? '+' : ''}{parseFloat(pick.edge_pct || 0).toFixed(1)}%
              </td>
              <td className="py-2">
                <span className={clsx('text-xs px-1.5 py-0.5 rounded-full border', tierColor(pick.tier))}>
                  {pick.tier}
                </span>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      {picks.length === 0 && (
        <div className="text-gray-600 text-sm py-8 text-center">
          Auto-tracked picks appear here after games settle (2am ET run)
        </div>
      )}
    </div>
  )
}

const STAT_OPTIONS = ['PTS','REB','AST','PRA','STL','BLK','3PM','PR','PA']
const today = () => new Date().toISOString().slice(0, 10)

function ManualTab({ picks }) {
  const qc = useQueryClient()
  const [form, setForm] = useState({
    player_name: '', stat_type: 'PRA', line_score: '', direction: 'UNDER',
    platform: 'prizepicks', stake: '10', pick_date: today(), notes: '',
  })
  const [open, setOpen] = useState(false)

  const add = useMutation({
    mutationFn: () => api.addManualPick({ ...form, line_score: parseFloat(form.line_score), stake: parseFloat(form.stake) }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['manual-picks'] })
      setForm(f => ({ ...f, player_name: '', line_score: '', notes: '' }))
      setOpen(false)
    },
  })

  const settle = useMutation({
    mutationFn: ({ id, result }) => api.settleManualPick(id, { result }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['manual-picks'] }),
  })

  const set = (k, v) => setForm(f => ({ ...f, [k]: v }))

  return (
    <div className="space-y-4">
      <div className="flex justify-between items-center">
        <span className="text-sm text-gray-400">{picks.length} picks logged</span>
        <button onClick={() => setOpen(o => !o)} className="btn-primary text-sm">
          {open ? 'Cancel' : '+ Log Pick'}
        </button>
      </div>

      {open && (
        <div className="card space-y-3">
          <div className="grid grid-cols-2 sm:grid-cols-3 gap-3">
            <div className="col-span-2 sm:col-span-1">
              <label className="text-xs text-gray-500 mb-1 block">Player</label>
              <input value={form.player_name} onChange={e => set('player_name', e.target.value)}
                placeholder="e.g. Angel Reese"
                className="w-full bg-surface-700 border border-surface-600 rounded px-3 py-2 text-sm text-white" />
            </div>
            <div>
              <label className="text-xs text-gray-500 mb-1 block">Stat</label>
              <select value={form.stat_type} onChange={e => set('stat_type', e.target.value)}
                className="w-full bg-surface-700 border border-surface-600 rounded px-3 py-2 text-sm text-white">
                {STAT_OPTIONS.map(s => <option key={s}>{s}</option>)}
              </select>
            </div>
            <div>
              <label className="text-xs text-gray-500 mb-1 block">Line</label>
              <input type="number" step="0.5" value={form.line_score} onChange={e => set('line_score', e.target.value)}
                placeholder="19.5"
                className="w-full bg-surface-700 border border-surface-600 rounded px-3 py-2 text-sm text-white" />
            </div>
            <div>
              <label className="text-xs text-gray-500 mb-1 block">Direction</label>
              <select value={form.direction} onChange={e => set('direction', e.target.value)}
                className="w-full bg-surface-700 border border-surface-600 rounded px-3 py-2 text-sm text-white">
                <option>OVER</option>
                <option>UNDER</option>
              </select>
            </div>
            <div>
              <label className="text-xs text-gray-500 mb-1 block">Platform</label>
              <select value={form.platform} onChange={e => set('platform', e.target.value)}
                className="w-full bg-surface-700 border border-surface-600 rounded px-3 py-2 text-sm text-white">
                <option value="prizepicks">PrizePicks</option>
                <option value="underdog">Underdog</option>
              </select>
            </div>
            <div>
              <label className="text-xs text-gray-500 mb-1 block">Stake ($)</label>
              <input type="number" step="1" value={form.stake} onChange={e => set('stake', e.target.value)}
                className="w-full bg-surface-700 border border-surface-600 rounded px-3 py-2 text-sm text-white" />
            </div>
            <div>
              <label className="text-xs text-gray-500 mb-1 block">Date</label>
              <input type="date" value={form.pick_date} onChange={e => set('pick_date', e.target.value)}
                className="w-full bg-surface-700 border border-surface-600 rounded px-3 py-2 text-sm text-white" />
            </div>
            <div className="col-span-2">
              <label className="text-xs text-gray-500 mb-1 block">Notes (optional)</label>
              <input value={form.notes} onChange={e => set('notes', e.target.value)}
                placeholder="e.g. part of 3-leg slate"
                className="w-full bg-surface-700 border border-surface-600 rounded px-3 py-2 text-sm text-white" />
            </div>
          </div>
          <button
            onClick={() => add.mutate()}
            disabled={!form.player_name || !form.line_score || add.isPending}
            className="btn-primary text-sm w-full">
            {add.isPending ? 'Saving...' : 'Save Pick'}
          </button>
        </div>
      )}

      <div className="overflow-x-auto">
        <table className="w-full text-sm">
          <thead>
            <tr className="text-gray-500 border-b border-surface-600 text-left">
              <th className="pb-2 pr-4">Date</th>
              <th className="pb-2 pr-4">Player</th>
              <th className="pb-2 pr-4">Stat</th>
              <th className="pb-2 pr-4 text-right">Line</th>
              <th className="pb-2 pr-4">Dir</th>
              <th className="pb-2 pr-4 text-right">Stake</th>
              <th className="pb-2">Result</th>
            </tr>
          </thead>
          <tbody>
            {picks.map(p => (
              <tr key={p.id} className="border-b border-surface-700/50">
                <td className="py-2 pr-4 text-gray-400 text-xs">{fmtDate(p.pick_date)}</td>
                <td className="py-2 pr-4 font-medium text-white">{p.player_name || '—'}</td>
                <td className="py-2 pr-4 text-gray-300 text-xs">{STAT_LABELS[p.stat_type] || p.stat_type}</td>
                <td className="py-2 pr-4 text-right font-mono">{fmtStat(p.line_score)}</td>
                <td className="py-2 pr-4 text-xs text-gray-400">{p.direction}</td>
                <td className="py-2 pr-4 text-right font-mono text-gray-300">${parseFloat(p.stake || 0).toFixed(2)}</td>
                <td className="py-2">
                  {p.result ? (
                    <span className={clsx('text-xs font-bold', p.result === 'HIT' ? 'text-lime-400' : 'text-orange-400')}>
                      {p.result}
                    </span>
                  ) : (
                    <div className="flex gap-1">
                      <button onClick={() => settle.mutate({ id: p.id, result: 'HIT' })}
                        className="text-xs px-2 py-0.5 rounded bg-lime-500/20 text-lime-400 hover:bg-lime-500/40">Hit</button>
                      <button onClick={() => settle.mutate({ id: p.id, result: 'MISS' })}
                        className="text-xs px-2 py-0.5 rounded bg-orange-500/20 text-orange-400 hover:bg-orange-500/40">Miss</button>
                    </div>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        {picks.length === 0 && (
          <div className="text-gray-600 text-sm py-8 text-center">No picks logged yet — hit "+ Log Pick" to add one</div>
        )}
      </div>
    </div>
  )
}

function PnLTab({ data }) {
  return (
    <div className="card">
      <h3 className="text-sm font-semibold text-gray-300 mb-4">Cumulative P&L (units)</h3>
      <div className="h-64">
        <ResponsiveContainer>
          <LineChart data={data}>
            <CartesianGrid strokeDasharray="3 3" stroke="#1c2a47" />
            <XAxis dataKey="date" tick={{ fill: '#6b7280', fontSize: 11 }} />
            <YAxis tick={{ fill: '#6b7280', fontSize: 11 }} />
            <Tooltip
              contentStyle={{ background: '#0f1629', border: '1px solid #243558', borderRadius: 8 }}
              labelStyle={{ color: '#9ca3af' }}
            />
            <ReferenceLine y={0} stroke="#374151" />
            <Line
              type="monotone"
              dataKey="cumulative_units"
              stroke="#14b8a6"
              strokeWidth={2}
              dot={false}
              name="Cumulative Units"
            />
          </LineChart>
        </ResponsiveContainer>
      </div>
      {data.length === 0 && (
        <div className="text-gray-600 text-sm text-center py-4">No settled picks yet</div>
      )}
    </div>
  )
}

function CalibrationTab({ data }) {
  const chartData = data.map(r => ({
    prob: Math.round(parseFloat(r.prob_bucket) * 100),
    actual: Math.round(parseFloat(r.actual_hit_rate) * 1000) / 10,
    n: parseInt(r.sample_size),
  }))

  return (
    <div className="card">
      <h3 className="text-sm font-semibold text-gray-300 mb-1">Model Calibration</h3>
      <p className="text-xs text-gray-500 mb-4">When model says X% probability, what % actually hit?</p>
      <div className="h-64">
        <ResponsiveContainer>
          <LineChart data={chartData}>
            <CartesianGrid strokeDasharray="3 3" stroke="#1c2a47" />
            <XAxis dataKey="prob" tick={{ fill: '#6b7280', fontSize: 11 }} label={{ value: 'Model Prob %', fill: '#6b7280', position: 'insideBottom', offset: -4 }} />
            <YAxis domain={[0, 100]} tick={{ fill: '#6b7280', fontSize: 11 }} label={{ value: 'Actual %', fill: '#6b7280', angle: -90, position: 'insideLeft' }} />
            <Tooltip
              contentStyle={{ background: '#0f1629', border: '1px solid #243558', borderRadius: 8 }}
              formatter={(v, n, p) => [`${v}% (n=${p.payload.n})`, 'Actual hit rate']}
            />
            {/* Perfect calibration line */}
            <ReferenceLine stroke="#374151" strokeDasharray="4 2"
              segment={[{ x: 50, y: 50 }, { x: 80, y: 80 }]}
              label={{ value: 'Perfect', fill: '#4b5563', fontSize: 10 }}
            />
            <Line type="monotone" dataKey="actual" stroke="#f59e0b" strokeWidth={2}
              dot={{ fill: '#f59e0b', r: 4 }} name="Actual hit rate" />
          </LineChart>
        </ResponsiveContainer>
      </div>
      {data.length === 0 && (
        <div className="text-gray-600 text-sm text-center py-4">Need settled picks to show calibration</div>
      )}
    </div>
  )
}
