import { useState } from 'react'
import { ChevronDown, ChevronRight, TrendingUp, TrendingDown } from 'lucide-react'
import clsx from 'clsx'
import { fmtStat, fmtEdge, fmtProb, tierColor, edgeColor, STAT_LABELS, TIER_DISPLAY } from '../utils/format'
import PlayerDrawer from './PlayerDrawer'

export default function PropCard({ pred, bankroll = 1000, kellyFrac = 0.25 }) {
  const [showDrawer, setShowDrawer] = useState(false)

  const isOver = pred.model_direction === 'OVER'
  const edgePct = parseFloat(pred.edge_pct || 0)
  const prob = parseFloat(pred.model_prob || 0)
  const stake = bankroll * parseFloat(
    kellyFrac === 1 ? pred.kelly_full
      : kellyFrac === 0.5 ? pred.kelly_half
      : pred.kelly_quarter || 0
  )

  const tierClass = tierColor(pred.confidence_tier)

  return (
    <>
      <div
        className={clsx(
          'card hover:border-brand-600/50 cursor-pointer transition-all',
          pred.confidence_tier === 'A' && 'border-amber-500/30',
          pred.confidence_tier === 'B' && 'border-emerald-500/30',
        )}
        onClick={() => setShowDrawer(true)}
      >
        <div className="flex items-start justify-between gap-3">
          {/* Left: player + stat */}
          <div className="min-w-0">
            <div className="flex items-center gap-2 flex-wrap">
              <span className="font-semibold text-white truncate">{pred.player_name}</span>
              <span className="text-xs text-gray-500">{pred.position}</span>
              <span className="text-xs text-gray-500">{pred.team_abbr}</span>
            </div>
            <div className="flex items-center gap-2 mt-1 flex-wrap">
              <span className="text-sm text-gray-300">
                {STAT_LABELS[pred.stat_type] || pred.stat_type}
              </span>
              <span className="font-mono font-bold text-lg text-white">{fmtStat(pred.line_score)}</span>
              <span className={clsx(
                'flex items-center gap-0.5 text-sm font-semibold',
                isOver ? 'text-emerald-400' : 'text-red-400'
              )}>
                {isOver ? <TrendingUp size={14} /> : <TrendingDown size={14} />}
                {pred.model_direction}
              </span>
            </div>
            <div className="text-xs text-gray-500 mt-0.5">
              vs {pred.opp_abbr} · {pred.game_time ? new Date(pred.game_time + 'Z').toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }) : ''}
            </div>
          </div>

          {/* Right: metrics */}
          <div className="flex flex-col items-end gap-1.5 shrink-0">
            <span className={clsx('text-xs font-semibold px-2 py-0.5 rounded-full border', tierClass)}>
              {pred.confidence_tier === 'A' ? 'PLAY' : pred.confidence_tier === 'B' ? 'Monitor' : 'Skip'}
            </span>
            <span className={clsx('font-mono text-sm font-bold', edgeColor(Math.abs(edgePct)))}>
              {fmtEdge(edgePct)} edge
            </span>
            <span className="font-mono text-xs text-gray-400">{fmtProb(prob)} prob</span>
          </div>
        </div>

        {/* Bottom bar: EV + Kelly stake */}
        <div className="flex items-center gap-4 mt-3 pt-3 border-t border-surface-600 text-xs text-gray-400">
          <span>EV: <span className={clsx('font-mono font-medium', parseFloat(pred.ev_per_unit) > 0 ? 'text-emerald-400' : 'text-red-400')}>
            {pred.ev_per_unit > 0 ? '+' : ''}{parseFloat(pred.ev_per_unit || 0).toFixed(3)}u
          </span></span>
          {stake > 0 && (
            <span>Kelly stake: <span className="font-mono text-white">${stake.toFixed(2)}</span></span>
          )}
          <span className="ml-auto text-gray-600">{pred.model_version}</span>
        </div>
      </div>

      {showDrawer && (
        <PlayerDrawer
          playerId={pred.player_id}
          statType={pred.stat_type}
          line={pred.line_score}
          onClose={() => setShowDrawer(false)}
        />
      )}
    </>
  )
}
