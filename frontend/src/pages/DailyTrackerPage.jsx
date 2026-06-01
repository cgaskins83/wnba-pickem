import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { ChevronDown, ChevronRight, TrendingUp, TrendingDown } from 'lucide-react'
import clsx from 'clsx'
import { api } from '../utils/api'
import { STAT_LABELS, fmtStat } from '../utils/format'

function todayStr() {
  return new Date().toISOString().slice(0, 10)
}

function resultBadge(result) {
  if (result === 'win' || result === 'hit' || result === 'HIT') {
    return <span className="text-xs font-bold text-lime-400 bg-lime-500/10 px-2 py-0.5 rounded">Hit</span>
  }
  if (result === 'loss' || result === 'miss' || result === 'MISS') {
    return <span className="text-xs font-bold text-orange-400 bg-orange-500/10 px-2 py-0.5 rounded">Miss</span>
  }
  return <span className="text-xs font-medium text-gray-500 bg-surface-700 px-2 py-0.5 rounded">Pending</span>
}

function SlateCard({ slate }) {
  const [expanded, setExpanded] = useState(true)
  const picks = slate.picks || []

  const totalStake = picks.reduce((s, p) => s + (parseFloat(p.stake) || 0), 0)
  const allHit = picks.length > 0 && picks.every(p => p.result === 'HIT' || p.result === 'hit')
  const anyMiss = picks.some(p => p.result === 'MISS' || p.result === 'miss')
  const slateResult = allHit ? 'win' : anyMiss ? 'loss' : 'pending'
  const payoutMult = parseFloat(slate.payout_mult) || 1
  // Profit: if win, stake * mult - stake; if loss, -stake; pending = 0
  // Use the first pick's stake as the slate stake (or sum — up to user)
  const slateStake = parseFloat(slate.stake_total) || totalStake
  const profit = slateResult === 'win'
    ? slateStake * payoutMult - slateStake
    : slateResult === 'loss'
    ? -slateStake
    : null

  return (
    <div className="card space-y-0 p-0 overflow-hidden">
      {/* Slate header */}
      <button
        className="w-full flex items-center justify-between px-4 py-3 hover:bg-surface-700/40 transition-colors"
        onClick={() => setExpanded(e => !e)}
      >
        <div className="flex items-center gap-3 text-left">
          <span className="text-white font-semibold">{slate.name || 'Unnamed Slate'}</span>
          <span className="text-xs text-gray-500 bg-surface-700 px-2 py-0.5 rounded">{payoutMult}x</span>
          <span className="text-xs text-gray-500">{slate.platform}</span>
        </div>
        <div className="flex items-center gap-3 shrink-0">
          {/* Slate result */}
          {slateResult === 'win' && (
            <span className="text-xs font-bold text-lime-400">
              Win +${profit?.toFixed(2)}
            </span>
          )}
          {slateResult === 'loss' && (
            <span className="text-xs font-bold text-orange-400">
              Loss -${Math.abs(profit ?? 0).toFixed(2)}
            </span>
          )}
          {slateResult === 'pending' && (
            <span className="text-xs text-gray-500">${slateStake.toFixed(2)} staked</span>
          )}
          {expanded ? <ChevronDown size={15} className="text-gray-500" /> : <ChevronRight size={15} className="text-gray-500" />}
        </div>
      </button>

      {/* Picks list */}
      {expanded && (
        <div className="border-t border-surface-600">
          {picks.length === 0 ? (
            <div className="px-4 py-3 text-gray-600 text-sm">No picks in this slate yet.</div>
          ) : (
            picks.map((pick, i) => {
              const isOver = pick.direction === 'OVER'
              return (
                <div
                  key={pick.id ?? i}
                  className={clsx(
                    'flex items-center justify-between px-4 py-2.5 text-sm',
                    i < picks.length - 1 && 'border-b border-surface-700/50'
                  )}
                >
                  {/* Pick info */}
                  <div className="flex items-center gap-3 min-w-0">
                    <span className={clsx(
                      'shrink-0',
                      isOver ? 'text-lime-400' : 'text-orange-400'
                    )}>
                      {isOver ? <TrendingUp size={13} /> : <TrendingDown size={13} />}
                    </span>
                    <div className="min-w-0">
                      <span className="font-medium text-white">{pick.player_name ?? pick.player_id ?? '—'}</span>
                      <span className="text-gray-500 ml-2 text-xs">
                        {STAT_LABELS[pick.stat_type] || pick.stat_type} {fmtStat(pick.line_score)} {pick.direction}
                      </span>
                    </div>
                  </div>
                  {/* Right: stake + result */}
                  <div className="flex items-center gap-3 shrink-0 ml-3">
                    <span className="text-gray-400 font-mono text-xs">${parseFloat(pick.stake || 0).toFixed(2)}</span>
                    {resultBadge(pick.result)}
                  </div>
                </div>
              )
            })
          )}
        </div>
      )}
    </div>
  )
}

function WeeklySummary({ data }) {
  if (!data) return null

  const summary = data.summary ?? {}
  const totalStaked = parseFloat(summary.total_staked ?? 0)
  const totalReturned = parseFloat(summary.total_returned ?? 0)
  const roi = totalStaked > 0 ? ((totalReturned - totalStaked) / totalStaked) * 100 : 0
  const winRate = parseFloat(summary.pick_hit_rate_pct ?? 0)
  const profit = totalReturned - totalStaked

  return (
    <div className="card space-y-3">
      <h2 className="font-semibold text-white text-sm">This Week</h2>
      <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
        <div className="bg-surface-700 rounded-xl p-3 text-center">
          <div className="text-xs text-gray-500 mb-1">Total Staked</div>
          <div className="font-mono font-bold text-white">${totalStaked.toFixed(2)}</div>
        </div>
        <div className="bg-surface-700 rounded-xl p-3 text-center">
          <div className="text-xs text-gray-500 mb-1">Returned</div>
          <div className="font-mono font-bold text-white">${totalReturned.toFixed(2)}</div>
        </div>
        <div className="bg-surface-700 rounded-xl p-3 text-center">
          <div className="text-xs text-gray-500 mb-1">ROI</div>
          <div className={clsx('font-mono font-bold', roi >= 0 ? 'text-lime-400' : 'text-orange-400')}>
            {roi >= 0 ? '+' : ''}{roi.toFixed(1)}%
          </div>
        </div>
        <div className="bg-surface-700 rounded-xl p-3 text-center">
          <div className="text-xs text-gray-500 mb-1">Win Rate</div>
          <div className="font-mono font-bold text-white">{winRate.toFixed(1)}%</div>
        </div>
      </div>
      <div className="flex items-center justify-between text-sm border-t border-surface-600 pt-3">
        <span className="text-gray-400">Net P&L</span>
        <span className={clsx('font-mono font-bold text-base', profit >= 0 ? 'text-lime-400' : 'text-orange-400')}>
          {profit >= 0 ? '+' : ''}${profit.toFixed(2)}
        </span>
      </div>
      {summary.slate_wins != null && (
        <div className="flex items-center justify-between text-sm">
          <span className="text-gray-400">Slates</span>
          <span className="text-gray-300 font-medium">
            {summary.slate_wins}W – {summary.slate_losses}L
            {summary.slates_pending > 0 && ` · ${summary.slates_pending} pending`}
          </span>
        </div>
      )}
    </div>
  )
}

export default function DailyTrackerPage() {
  const [date, setDate] = useState(todayStr())

  const { data: slates, isLoading, isError } = useQuery({
    queryKey: ['daily-slates', date],
    queryFn: () => api.getSlates({ date }),
    retry: 1,
  })

  const { data: weeklySummary } = useQuery({
    queryKey: ['slates-weekly'],
    queryFn: api.getWeeklySummary,
    retry: 1,
  })

  const slateList = Array.isArray(slates) ? slates : []

  return (
    <div className="space-y-5">
      {/* Header */}
      <div className="flex items-center justify-between flex-wrap gap-3">
        <div>
          <h1 className="text-2xl font-bold text-white">Daily Tracker</h1>
          <div className="text-sm text-gray-400 mt-0.5">
            {slateList.length} slate{slateList.length !== 1 ? 's' : ''} · {date}
          </div>
        </div>
        <input
          type="date"
          value={date}
          onChange={(e) => setDate(e.target.value)}
          className="input text-sm"
        />
      </div>

      {/* Slates */}
      {isLoading && (
        <div className="text-gray-500 text-sm py-8 text-center">Loading slates...</div>
      )}

      {isError && (
        <div className="text-red-400 text-sm py-4 text-center bg-red-900/20 rounded-xl border border-red-500/30 px-4">
          Could not load slates. The /api/slates endpoint may not be set up yet.
        </div>
      )}

      {!isLoading && !isError && slateList.length === 0 && (
        <div className="text-gray-600 text-sm py-12 text-center">
          No slates logged for {date}. Hit "Play" on any pick to log your first bet.
        </div>
      )}

      {!isLoading && slateList.map(slate => (
        <SlateCard key={slate.id} slate={slate} />
      ))}

      {/* Weekly summary */}
      <WeeklySummary data={weeklySummary} />
    </div>
  )
}
