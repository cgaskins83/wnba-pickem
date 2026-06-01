import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { TrendingUp, TrendingDown, ArrowUpDown, PlayCircle } from 'lucide-react'
import clsx from 'clsx'
import { api } from '../utils/api'
import { PPFilterBar } from '../components/FilterBar'
import { fmtStat, fmtEdge, fmtProb, fmtTime, tierColor, edgeColor, STAT_LABELS } from '../utils/format'
import PlayerDrawer from '../components/PlayerDrawer'
import InfoTooltip from '../components/InfoTooltip'
import BetLogModal from '../components/BetLogModal'

const SORT_KEYS = { edge: 'edge_pct', prob: 'model_prob', line: 'line_score' }

export default function PrizePicksPage() {
  const [tier, setTier] = useState('')
  const [oddsType, setOddsType] = useState('standard')
  const [selectedPlayer, setSelectedPlayer] = useState(null)
  const [sortBy, setSortBy] = useState('edge')
  const [sortDir, setSortDir] = useState('desc')
  const [betPick, setBetPick] = useState(null)

  const { data: board, isLoading } = useQuery({
    queryKey: ['pp-board', tier, oddsType],
    queryFn: () => api.getPPBoard({ ...(tier ? { tier } : {}), ...(oddsType ? { odds_type: oddsType } : {}) }),
    refetchInterval: 5 * 60_000,
  })

  const { data: status } = useQuery({
    queryKey: ['pp-status'],
    queryFn: api.getPPStatus,
  })

  const raw = board || []
  const lastFetch = status?.['last_pp_fetch']?.value

  const rows = [...raw].sort((a, b) => {
    const key = SORT_KEYS[sortBy]
    const av = parseFloat(a[key] ?? 0)
    const bv = parseFloat(b[key] ?? 0)
    return sortDir === 'desc' ? bv - av : av - bv
  })

  function handleSort(col) {
    if (sortBy === col) setSortDir(d => d === 'desc' ? 'asc' : 'desc')
    else { setSortBy(col); setSortDir('desc') }
  }

  function SortIcon({ col }) {
    if (sortBy !== col) return <ArrowUpDown size={11} className="inline ml-1 opacity-30" />
    return <span className="inline ml-1 text-xs">{sortDir === 'desc' ? '↓' : '↑'}</span>
  }

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between flex-wrap gap-3">
        <div>
          <h1 className="text-2xl font-bold text-white">PrizePicks Live Board</h1>
          <div className="text-sm text-gray-400">
            {rows.length} picks · {lastFetch ? `Updated ${fmtTime(lastFetch)}` : 'No data yet'}
          </div>
        </div>
      </div>

      <PPFilterBar tier={tier} onTierChange={setTier} oddsType={oddsType} onOddsTypeChange={setOddsType} />

      {isLoading ? (
        <div className="text-gray-500 text-sm py-8 text-center">Loading board...</div>
      ) : rows.length === 0 ? (
        <div className="text-gray-500 text-sm py-12 text-center">
          No picks available. The 9am ET fetch will populate the board automatically once a valid cookie is set.
        </div>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead>
              <tr className="text-gray-500 border-b border-surface-600 text-left">
                <th className="pb-2 pr-4">Player</th>
                <th className="pb-2 pr-4">Stat</th>
                <th className="pb-2 pr-4 text-right cursor-pointer select-none hover:text-gray-300" onClick={() => handleSort('line')}>
                  PP Line<SortIcon col="line" />
                </th>
                <th className="pb-2 pr-4 text-right">Model</th>
                <th className="pb-2 pr-4">Direction</th>
                <th className="pb-2 pr-4 text-right cursor-pointer select-none hover:text-gray-300" onClick={() => handleSort('edge')}>
                  <InfoTooltip text="Your advantage over 50/50. Higher = better bet">Edge</InfoTooltip>
                  <SortIcon col="edge" />
                </th>
                <th className="pb-2 pr-4 text-right cursor-pointer select-none hover:text-gray-300" onClick={() => handleSort('prob')}>
                  <InfoTooltip text="Chance this pick wins. 65% = wins 6-7 out of 10">Prob</InfoTooltip>
                  <SortIcon col="prob" />
                </th>
                <th className="pb-2 pr-4">
                  <InfoTooltip text="A = best picks (edge ≥9%), B = good (5–9%), C = decent (3–5%)">Tier</InfoTooltip>
                </th>
                <th className="pb-2"></th>
              </tr>
            </thead>
            <tbody>
              {rows.map(row => {
                const isOver = row.model_direction === 'OVER'
                const edgePct = parseFloat(row.edge_pct || 0)
                return (
                  <tr
                    key={row.id}
                    className="border-b border-surface-700/50 hover:bg-surface-700/30 cursor-pointer"
                    onClick={() => setSelectedPlayer({ id: row.player_id, stat: row.stat_type, line: row.line_score })}
                  >
                    <td className="py-2.5 pr-4">
                      <div className="flex items-center gap-1.5">
                        <span className="font-medium text-white">{row.player_name}</span>
                        {row.odds_type === 'goblin' && (
                          <span title="Goblin — OVER only" className="text-base leading-none">👺</span>
                        )}
                        {row.odds_type === 'demon' && (
                          <span title="Demon — OVER only" className="text-base leading-none">😈</span>
                        )}
                      </div>
                      <div className="text-xs text-gray-500">{row.team_abbr} · {row.opp_abbr}</div>
                    </td>
                    <td className="py-2.5 pr-4 text-gray-300">{STAT_LABELS[row.stat_type] || row.stat_type}</td>
                    <td className="py-2.5 pr-4 text-right font-mono font-bold text-white">{fmtStat(row.pp_line || row.line_score)}</td>
                    <td className="py-2.5 pr-4 text-right font-mono text-gray-400">
                      {row.model_pred != null ? parseFloat(row.model_pred).toFixed(1) : '—'}
                    </td>
                    <td className="py-2.5 pr-4">
                      <span className={clsx('flex items-center gap-1 text-xs font-semibold',
                        isOver ? 'text-lime-400' : 'text-orange-400')}>
                        {isOver ? <TrendingUp size={12} /> : <TrendingDown size={12} />}
                        {row.model_direction}
                      </span>
                    </td>
                    <td className={clsx('py-2.5 pr-4 text-right font-mono font-bold', edgeColor(Math.abs(edgePct)))}>
                      {fmtEdge(edgePct)}
                    </td>
                    <td className="py-2.5 pr-4 text-right font-mono text-gray-400">{fmtProb(row.model_prob)}</td>
                    <td className="py-2.5 pr-4">
                      <span className={clsx('text-xs font-semibold px-2 py-0.5 rounded-full border', tierColor(row.tier))}>
                        {row.tier}
                      </span>
                    </td>
                    <td className="py-2.5">
                      <button
                        onClick={(e) => {
                          e.stopPropagation()
                          setBetPick(row)
                        }}
                        className="flex items-center gap-1 bg-brand-500/20 hover:bg-brand-500/40 text-brand-400 border border-brand-500/50 hover:border-brand-400 rounded-lg px-2.5 py-1 text-xs font-bold transition-all hover:shadow-[0_0_10px_rgba(255,107,53,0.35)] whitespace-nowrap"
                        aria-label={`Log bet for ${row.player_name}`}
                      >
                        <PlayCircle size={12} />
                        Play
                      </button>
                    </td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
      )}

      {selectedPlayer && (
        <PlayerDrawer
          playerId={selectedPlayer.id}
          statType={selectedPlayer.stat}
          line={selectedPlayer.line}
          onClose={() => setSelectedPlayer(null)}
        />
      )}

      {betPick && (
        <BetLogModal
          pick={betPick}
          platform="PrizePicks"
          onClose={() => setBetPick(null)}
        />
      )}
    </div>
  )
}
