import { useState, useEffect } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { X, ChevronDown } from 'lucide-react'
import clsx from 'clsx'
import { api } from '../utils/api'
import { STAT_LABELS, fmtStat, fmtEdge, fmtProb } from '../utils/format'

const PAYOUT_OPTIONS = [
  { legs: 2, mult: 2,  label: '2x (2-leg)' },
  { legs: 3, mult: 3,  label: '3x (3-leg)' },
  { legs: 4, mult: 5,  label: '5x (4-leg)' },
  { legs: 5, mult: 10, label: '10x (5-leg)' },
]

function todayStr() {
  return new Date().toISOString().slice(0, 10)
}

function defaultSlateName() {
  const d = new Date()
  const month = String(d.getMonth() + 1).padStart(2, '0')
  const day = String(d.getDate()).padStart(2, '0')
  return `Slate - ${d.getFullYear()}-${month}-${day}`
}

/**
 * BetLogModal — logs a pick to a new or existing slate.
 *
 * Props:
 *   pick     — { player_name, player_id, stat_type, line_score, model_direction,
 *                edge_pct, model_prob, ev_per_unit, confidence_tier,
 *                game_id, id (prediction_id) }
 *   platform — "PrizePicks" | "Today's Board"
 *   onClose  — callback to close modal
 */
export default function BetLogModal({ pick, platform, onClose }) {
  const qc = useQueryClient()

  // Existing slates for today — used in "Add to existing" flow
  const { data: existingSlates, isLoading: slatesLoading } = useQuery({
    queryKey: ['slates-today'],
    queryFn: () => api.getSlates({ date: todayStr() }),
    // Don't crash if endpoint not available yet
    retry: false,
  })

  const [mode, setMode] = useState('new') // 'new' | 'existing'
  const [selectedSlateId, setSelectedSlateId] = useState('')
  const [slateName, setSlateName] = useState(defaultSlateName())
  const [payoutMult, setPayoutMult] = useState(3)
  const [stake, setStake] = useState('10')
  const [error, setError] = useState(null)

  // Pre-select first existing slate when data loads
  useEffect(() => {
    if (existingSlates?.length > 0 && !selectedSlateId) {
      setSelectedSlateId(String(existingSlates[0].id))
    }
  }, [existingSlates, selectedSlateId])

  const addPickMutation = useMutation({
    mutationFn: async () => {
      setError(null)
      let slateId = selectedSlateId

      if (mode === 'new') {
        const platformKey = platform.toLowerCase() === 'prizepicks' ? 'prizepicks'
          : platform.toLowerCase() === 'underdog' ? 'underdog'
          : 'other'
        const slate = await api.createSlate({
          name: slateName.trim() || defaultSlateName(),
          platform: platformKey,
          date: todayStr(),
          payout_mult: payoutMult,
        })
        slateId = slate.id
      }

      if (!slateId) throw new Error('No slate selected')

      await api.addPickToSlate(slateId, {
        player_id: pick.player_id ?? null,
        game_id: pick.game_id ?? null,
        stat_type: pick.stat_type,
        line_score: pick.line_score,
        direction: pick.model_direction,
        stake: parseFloat(stake) || 0,
        // PP board rows have prediction_id; BoardPage prediction rows use id
        prediction_id: pick.prediction_id ?? pick.id ?? null,
      })
    },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['slates-today'] })
      qc.invalidateQueries({ queryKey: ['daily-slates'] })
      onClose()
    },
    onError: (err) => {
      setError(err?.message || 'Failed to save pick. Please try again.')
    },
  })

  // Close on Escape
  useEffect(() => {
    function onKey(e) { if (e.key === 'Escape') onClose() }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [onClose])

  const stakeNum = parseFloat(stake) || 0
  const mult = mode === 'new'
    ? payoutMult
    : (existingSlates?.find(s => String(s.id) === selectedSlateId)?.payout_mult ?? 1)
  const potentialPayout = stakeNum * mult

  const canSubmit =
    !addPickMutation.isPending &&
    stakeNum > 0 &&
    (mode === 'new' ? slateName.trim().length > 0 : !!selectedSlateId)

  return (
    /* Backdrop */
    <div
      className="fixed inset-0 z-50 flex items-end sm:items-center justify-center p-0 sm:p-4"
      onClick={onClose}
    >
      {/* Scrim */}
      <div className="absolute inset-0 bg-black/60" />

      {/* Sheet */}
      <div
        className="relative z-10 w-full sm:max-w-md bg-surface-800 border border-surface-600 rounded-t-2xl sm:rounded-2xl shadow-2xl"
        onClick={(e) => e.stopPropagation()}
      >
        {/* Header */}
        <div className="flex items-center justify-between px-4 pt-4 pb-3 border-b border-surface-600">
          <h2 className="font-bold text-white text-base">Log Bet</h2>
          <button
            onClick={onClose}
            className="text-gray-400 hover:text-white p-1 rounded-lg hover:bg-surface-700 transition-colors"
            aria-label="Close"
          >
            <X size={18} />
          </button>
        </div>

        <div className="px-4 py-4 space-y-4">
          {/* Pick summary */}
          <div className="bg-surface-700 rounded-xl p-3 space-y-1">
            <div className="flex items-center justify-between">
              <span className="font-semibold text-white">{pick.player_name ?? '—'}</span>
              <span className="text-xs text-gray-400 bg-surface-600 rounded px-2 py-0.5">{platform}</span>
            </div>
            <div className="flex items-center gap-2 text-sm">
              <span className="text-gray-300">{STAT_LABELS[pick.stat_type] || pick.stat_type}</span>
              <span className="font-mono font-bold text-white">{fmtStat(pick.line_score)}</span>
              <span className={clsx(
                'font-semibold text-xs px-1.5 py-0.5 rounded',
                pick.model_direction === 'OVER'
                  ? 'text-lime-400 bg-lime-500/10'
                  : 'text-orange-400 bg-orange-500/10'
              )}>
                {pick.model_direction}
              </span>
            </div>
            <div className="flex items-center gap-3 text-xs text-gray-500 pt-0.5">
              {pick.edge_pct != null && (
                <span>Edge: <span className="text-amber-400 font-mono">{fmtEdge(parseFloat(pick.edge_pct))}</span></span>
              )}
              {pick.model_prob != null && (
                <span>Prob: <span className="text-gray-300 font-mono">{fmtProb(pick.model_prob)}</span></span>
              )}
              {(pick.confidence_tier || pick.tier) && (
                <span>Tier: <span className="text-gray-300 font-mono">{pick.confidence_tier || pick.tier}</span></span>
              )}
            </div>
          </div>

          {/* New / existing toggle */}
          {existingSlates && existingSlates.length > 0 && (
            <div className="flex rounded-lg overflow-hidden border border-surface-600">
              <button
                onClick={() => setMode('new')}
                className={clsx(
                  'flex-1 py-2 text-sm font-medium transition-colors',
                  mode === 'new'
                    ? 'bg-brand-500/25 text-brand-400'
                    : 'text-gray-400 hover:text-gray-200'
                )}
              >
                New Slate
              </button>
              <button
                onClick={() => setMode('existing')}
                className={clsx(
                  'flex-1 py-2 text-sm font-medium transition-colors border-l border-surface-600',
                  mode === 'existing'
                    ? 'bg-brand-500/25 text-brand-400'
                    : 'text-gray-400 hover:text-gray-200'
                )}
              >
                Add to Existing
              </button>
            </div>
          )}

          {/* New slate fields */}
          {mode === 'new' && (
            <div className="space-y-3">
              <div>
                <label className="text-xs text-gray-400 mb-1 block">Slate Name</label>
                <input
                  type="text"
                  value={slateName}
                  onChange={(e) => setSlateName(e.target.value)}
                  className="input w-full"
                  placeholder="e.g. Sunday Power Play"
                />
              </div>
              <div>
                <label className="text-xs text-gray-400 mb-1.5 block">Payout Multiplier</label>
                <div className="flex gap-2">
                  {PAYOUT_OPTIONS.map(opt => (
                    <button
                      key={opt.mult}
                      onClick={() => setPayoutMult(opt.mult)}
                      className={clsx(
                        'flex-1 py-2 rounded-lg text-sm font-semibold border transition-colors',
                        payoutMult === opt.mult
                          ? 'bg-brand-500/25 border-brand-400 text-brand-400'
                          : 'border-surface-600 text-gray-400 hover:border-gray-500 hover:text-gray-200'
                      )}
                    >
                      {opt.mult}x
                    </button>
                  ))}
                </div>
                <div className="text-xs text-gray-600 mt-1">
                  {PAYOUT_OPTIONS.find(o => o.mult === payoutMult)?.label}
                </div>
              </div>
            </div>
          )}

          {/* Existing slate selector */}
          {mode === 'existing' && (
            <div>
              <label className="text-xs text-gray-400 mb-1 block">Select Slate</label>
              {slatesLoading ? (
                <div className="text-gray-500 text-sm">Loading slates...</div>
              ) : (
                <div className="relative">
                  <select
                    value={selectedSlateId}
                    onChange={(e) => setSelectedSlateId(e.target.value)}
                    className="input w-full appearance-none pr-8"
                  >
                    {(existingSlates || []).map(s => (
                      <option key={s.id} value={String(s.id)}>
                        {s.name} ({s.payout_mult}x)
                      </option>
                    ))}
                  </select>
                  <ChevronDown size={14} className="absolute right-3 top-1/2 -translate-y-1/2 text-gray-400 pointer-events-none" />
                </div>
              )}
            </div>
          )}

          {/* Stake */}
          <div>
            <label className="text-xs text-gray-400 mb-1 block">Stake ($)</label>
            <input
              type="number"
              min="0"
              step="5"
              value={stake}
              onChange={(e) => setStake(e.target.value)}
              className="input w-full text-lg font-mono"
              placeholder="10"
            />
            {stakeNum > 0 && (
              <div className="text-xs text-gray-500 mt-1">
                Potential payout: <span className="text-lime-400 font-mono">${potentialPayout.toFixed(2)}</span>
                {' '}(+${(potentialPayout - stakeNum).toFixed(2)} profit)
              </div>
            )}
          </div>

          {/* Error */}
          {error && (
            <div className="bg-red-900/30 border border-red-500/40 text-red-300 text-xs rounded-lg px-3 py-2">
              {error}
            </div>
          )}

          {/* Submit */}
          <button
            onClick={() => addPickMutation.mutate()}
            disabled={!canSubmit}
            className={clsx(
              'w-full py-3 rounded-xl font-semibold text-sm transition-colors',
              canSubmit
                ? 'bg-brand-500 hover:bg-brand-400 text-white shadow-[0_0_16px_rgba(255,107,53,0.4)] hover:shadow-[0_0_24px_rgba(255,107,53,0.6)]'
                : 'bg-surface-700 text-gray-600 cursor-not-allowed'
            )}
          >
            {addPickMutation.isPending ? 'Saving...' : 'Confirm Bet'}
          </button>
        </div>
      </div>
    </div>
  )
}
