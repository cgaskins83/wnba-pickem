import { useState } from 'react'
import { TrendingUp, TrendingDown, PlayCircle } from 'lucide-react'
import clsx from 'clsx'
import { fmtStat, fmtEdge, fmtProb, fmtTime, tierColor, edgeColor, STAT_LABELS } from '../utils/format'
import PlayerDrawer from './PlayerDrawer'
import InfoTooltip from './InfoTooltip'
import BetLogModal from './BetLogModal'

export default function PropCard({ pred, bankroll = 1000, kellyFrac = 0.25 }) {
  const [showDrawer, setShowDrawer] = useState(false)
  const [showBetModal, setShowBetModal] = useState(false)

  const isOver = pred.model_direction === 'OVER'
  const edgePct = parseFloat(pred.edge_pct || 0)
  const prob = parseFloat(pred.model_prob || 0)
  const kellyKey = kellyFrac === 1 ? pred.kelly_full
    : kellyFrac === 0.5 ? pred.kelly_half
    : pred.kelly_quarter
  const stake = bankroll * parseFloat(kellyKey || 0)

  const tierClass = tierColor(pred.confidence_tier)
  const mktSide = pred.mkt_side_at_pp ?? pred.mkt_side ?? null
  const hasConflict = mktSide != null && pred.model_direction !== mktSide

  return (
    <>
      <div
        className={clsx(
          'card cursor-pointer transition-all',
          hasConflict && 'border-red-500/30 hover:border-red-500/50',
          !hasConflict && pred.confidence_tier === 'A' && 'border-amber-400/50 shadow-[0_0_16px_rgba(251,191,36,0.18)] hover:shadow-[0_0_24px_rgba(251,191,36,0.32)] hover:border-amber-400/70',
          !hasConflict && pred.confidence_tier === 'B' && 'border-cyan-500/35 hover:border-cyan-400/55',
          !hasConflict && pred.confidence_tier === 'C' && 'border-violet-500/30 hover:border-violet-400/50',
          !hasConflict && !pred.confidence_tier && 'hover:border-brand-500/40',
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
                isOver ? 'text-lime-400' : 'text-orange-400'
              )}>
                {isOver ? <TrendingUp size={14} /> : <TrendingDown size={14} />}
                {pred.model_direction}
              </span>
            </div>
            <div className="text-xs text-gray-500 mt-0.5">
              vs {pred.opp_abbr} · {fmtTime(pred.game_time)}
              {pred.l5_avg != null && (
                <span className="ml-2 text-gray-400">
                  L5 avg: <span className="text-white font-mono">{parseFloat(pred.l5_avg).toFixed(1)}</span>
                </span>
              )}
            </div>
          </div>

          {/* Right: tier badge + metrics */}
          <div className="flex flex-col items-end gap-1.5 shrink-0">
            {hasConflict && (
              <span className="text-xs font-bold px-2 py-0.5 rounded-full border border-red-500/60 bg-red-500/10 text-red-400">
                ⚠ FADE
              </span>
            )}
            <span className={clsx(
              'text-xs font-semibold px-2 py-0.5 rounded-full border',
              hasConflict ? 'border-gray-600 text-gray-500 bg-transparent' : tierClass
            )}>
              <InfoTooltip text="A = best picks (edge ≥9%), B = good (5–9%), C = decent (3–5%)">
                {hasConflict ? 'CAUTION' : pred.confidence_tier === 'A' ? 'PLAY' : pred.confidence_tier === 'B' ? 'Monitor' : 'Skip'}
              </InfoTooltip>
            </span>
            <span className={clsx('font-mono text-sm font-bold', edgeColor(Math.abs(edgePct)))}>
              <InfoTooltip text="Your advantage over 50/50. Higher = better bet">
                {fmtEdge(edgePct)} edge
              </InfoTooltip>
            </span>
            <span className="font-mono text-xs text-gray-400">
              <InfoTooltip text="Chance this pick wins. 65% = wins 6-7 out of 10">
                {fmtProb(prob)} prob
              </InfoTooltip>
            </span>
          </div>
        </div>

        {/* Market consensus row */}
        {pred.mkt_line != null && (
          <div className={clsx(
            'flex items-center gap-2 mt-2 pt-2 border-t border-surface-700 text-xs flex-wrap',
            ((pred.mkt_line_gap !== 0 && pred.mkt_edge_at_pp != null)
              ? pred.mkt_edge_at_pp
              : pred.mkt_edge) > 0 ? 'text-lime-400' : 'text-gray-400'
          )}>
            <span className="font-semibold text-gray-300">MKT</span>
            {pred.mkt_line_gap !== 0 ? (
              // Line gap case — the gap itself is the signal
              <>
                <span>
                  PP <span className="font-mono text-white">{pred.line_score}</span>
                  {' vs mkt '}
                  <span className="font-mono text-white">{pred.mkt_line}</span>
                </span>
                <span className={clsx(
                  'font-mono font-bold',
                  Math.abs(pred.mkt_line_gap) >= 0.5 ? 'text-amber-400' : 'text-gray-400'
                )}>
                  {pred.mkt_line_gap > 0 ? '+' : ''}{pred.mkt_line_gap} line gap
                </span>
                <span className="text-gray-500">
                  ({pred.mkt_prob_at_pp != null ? pred.mkt_side_at_pp : pred.mkt_side}{' '}
                  {((pred.mkt_prob_at_pp ?? pred.mkt_prob) * 100).toFixed(0)}%
                  {pred.mkt_prob_at_pp != null ? ' @PP' : ''} · {pred.mkt_books}bk)
                </span>
              </>
            ) : (
              // Same line — market prob is the signal
              <>
                <span className="font-mono text-white">{pred.mkt_line}</span>
                <span className={clsx(
                  'font-semibold',
                  pred.mkt_edge > 0 ? 'text-lime-400' : 'text-gray-400'
                )}>
                  {pred.mkt_side} {(pred.mkt_prob * 100).toFixed(0)}%
                </span>
                <span className="text-gray-500">{pred.mkt_books}bk</span>
                <span className={clsx(
                  pred.model_direction === pred.mkt_side ? 'text-lime-500' : 'text-orange-400'
                )}>
                  {pred.model_direction === pred.mkt_side ? '✓model' : '✗model'}
                </span>
              </>
            )}
          </div>
        )}

        {/* Bottom bar: EV + Kelly + Play button */}
        <div className="flex items-center gap-3 mt-3 pt-3 border-t border-surface-600 text-xs text-gray-400">
          <span>
            <InfoTooltip text="Average profit per $1 bet. Positive = good, higher = better">EV</InfoTooltip>
            : <span className={clsx('font-mono font-medium', parseFloat(pred.ev_per_unit) > 0 ? 'text-lime-400' : 'text-orange-400')}>
              {pred.ev_per_unit > 0 ? '+' : ''}{parseFloat(pred.ev_per_unit || 0).toFixed(3)}u
            </span>
          </span>
          {stake > 0 && (
            <span>
              <InfoTooltip text="Suggested bet size based on how strong the pick is">Kelly</InfoTooltip>
              : <span className="font-mono text-white">${stake.toFixed(2)}</span>
            </span>
          )}
          <span className="ml-auto text-gray-600">{pred.model_version}</span>

          {/* Play button */}
          <button
            onClick={(e) => { e.stopPropagation(); setShowBetModal(true) }}
            className="flex items-center gap-1 bg-brand-500/20 hover:bg-brand-500/40 text-brand-400 border border-brand-500/50 hover:border-brand-400 rounded-lg px-2.5 py-1 text-xs font-bold transition-all hover:shadow-[0_0_10px_rgba(255,107,53,0.35)]"
            aria-label="Log bet"
          >
            <PlayCircle size={12} />
            Play
          </button>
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

      {showBetModal && (
        <BetLogModal
          pick={pred}
          platform="Today's Board"
          onClose={() => setShowBetModal(false)}
        />
      )}
    </>
  )
}
