import { useState } from 'react'
import { useQuery, useMutation } from '@tanstack/react-query'
import { Search, ChevronDown, Trash2 } from 'lucide-react'
import clsx from 'clsx'
import { api } from '../utils/api'
import { fmtEdge, fmtProb, STAT_LABELS } from '../utils/format'

const STAT_TYPES = ['PTS', 'REB', 'AST', 'PRA', 'PR', 'PA', 'STL', 'BLK', '3PM']
const PLATFORMS  = ['PrizePicks', 'ParlayPlay', 'Chalkboard', 'Dabble', 'Other']

const TIER_STYLE = {
  A:    'bg-amber-500/25 text-amber-300 border-amber-400/50 shadow-[0_0_8px_rgba(251,191,36,0.2)]',
  B:    'bg-cyan-500/20  text-cyan-300  border-cyan-400/40',
  C:    'bg-violet-500/20 text-violet-300 border-violet-400/40',
  NONE: 'bg-surface-700  text-gray-500  border-surface-600',
}
const TIER_LABEL = { A: 'Play', B: 'Monitor', C: 'Skip', NONE: 'No Edge' }

const ODDS_BADGE = {
  goblin: 'bg-emerald-500/20 text-emerald-300 border-emerald-500/40',
  demon:  'bg-red-500/20    text-red-300    border-red-500/40',
}

function LadderTable({ lines, playerName }) {
  if (!lines.length) {
    return (
      <p className="text-sm text-gray-500 text-center py-5">
        No PrizePicks lines up for {playerName} right now — use the manual checker below.
      </p>
    )
  }

  // Group by stat_type
  const bystat = {}
  for (const l of lines) {
    if (!bystat[l.stat_type]) bystat[l.stat_type] = []
    bystat[l.stat_type].push(l)
  }

  return (
    <div className="space-y-4">
      {Object.entries(bystat).map(([stat, rows]) => (
        <div key={stat}>
          <div className="text-xs font-semibold text-gray-400 uppercase tracking-wider mb-1 px-1">
            {STAT_LABELS[stat] || stat}
          </div>
          <div className="card p-0 overflow-x-auto">
            <table className="w-full text-sm">
              <thead>
                <tr className="border-b border-surface-600 text-xs text-gray-500 uppercase tracking-wide">
                  <th className="text-right px-4 py-2">Line</th>
                  <th className="text-center px-3 py-2">Type</th>
                  <th className="text-left px-4 py-2">Model</th>
                  <th className="text-left px-4 py-2">Market</th>
                  <th className="text-center px-3 py-2">Tier</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((r, i) => {
                  const hasModel  = r.model_direction != null
                  const hasMkt    = r.mkt_side_at_pp != null
                  const conflict  = r.hasConflict
                  const mktProb   = r.mkt_prob_at_pp
                  const mktSide   = r.mkt_side_at_pp
                  const tierStyle = conflict
                    ? 'bg-surface-700 text-gray-500 border-surface-600'
                    : (TIER_STYLE[r.confidence_tier] || TIER_STYLE.NONE)
                  const tierLabel = conflict ? 'CAUTION' : (TIER_LABEL[r.confidence_tier] || r.confidence_tier || '—')

                  return (
                    <tr key={i} className={clsx(
                      'border-b border-surface-700/50',
                      conflict && 'bg-red-500/5'
                    )}>
                      {/* Line */}
                      <td className="px-4 py-2.5 text-right font-mono font-bold text-white">
                        {r.line_score}
                      </td>

                      {/* Odds type badge */}
                      <td className="px-3 py-2.5 text-center">
                        {r.odds_type && r.odds_type !== 'standard' ? (
                          <span className={clsx(
                            'text-xs font-semibold px-1.5 py-0.5 rounded border',
                            ODDS_BADGE[r.odds_type] || 'bg-surface-700 text-gray-400 border-surface-600'
                          )}>
                            {r.odds_type}
                          </span>
                        ) : (
                          <span className="text-xs text-gray-600">std</span>
                        )}
                      </td>

                      {/* Model column */}
                      <td className="px-4 py-2.5">
                        {hasModel ? (
                          <span className={clsx(
                            'text-xs font-semibold',
                            r.model_direction === 'OVER' ? 'text-lime-400' : 'text-orange-400'
                          )}>
                            {r.model_direction} {fmtProb(r.model_prob)}
                          </span>
                        ) : (
                          <span className="text-xs text-gray-600">—</span>
                        )}
                      </td>

                      {/* Market column */}
                      <td className="px-4 py-2.5">
                        {hasMkt ? (
                          <span className={clsx(
                            'text-xs font-semibold',
                            conflict ? 'text-red-400' : 'text-gray-300'
                          )}>
                            {conflict && '⚠ '}
                            {mktSide} {(mktProb * 100).toFixed(0)}% @PP
                            {r.mkt_books && (
                              <span className="ml-1 text-gray-500 font-normal">({r.mkt_books}bk)</span>
                            )}
                          </span>
                        ) : (
                          <span className="text-xs text-gray-600">no data</span>
                        )}
                      </td>

                      {/* Tier */}
                      <td className="px-3 py-2.5 text-center">
                        <span className={clsx('text-xs font-semibold px-2 py-0.5 rounded-full border', tierStyle)}>
                          {tierLabel}
                        </span>
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
        </div>
      ))}
    </div>
  )
}

export default function LineCheckerPage() {
  const [search, setSearch]     = useState('')
  const [player, setPlayer]     = useState(null)
  const [stat, setStat]         = useState('PTS')
  const [line, setLine]         = useState('')
  const [platform, setPlatform] = useState('PrizePicks')
  const [results, setResults]   = useState([])

  const { data: players } = useQuery({
    queryKey: ['player-search', search],
    queryFn: () => api.getPlayers({ search, limit: 8 }),
    enabled: search.length >= 2,
  })

  const { data: ladder, isLoading: ladderLoading } = useQuery({
    queryKey: ['ladder', player?.id],
    queryFn: () => api.getPlayerLineLadder(player.id),
    enabled: !!player?.id,
  })

  const check = useMutation({
    mutationFn: () => api.checkLine({
      player_id:  player.id,
      stat_type:  stat,
      line_score: parseFloat(line),
      store:      false,
    }),
    onSuccess: (data) => {
      setResults(prev => [{
        id:        Date.now(),
        platform,
        player:    player.name,
        team:      player.team_abbr,
        stat,
        line:      parseFloat(line),
        direction: data.model_direction,
        prob:      data.model_prob,
        edge:      data.edge_pct,
        tier:      data.confidence_tier,
      }, ...prev])
    },
  })

  const canCheck = player && line && !isNaN(parseFloat(line))

  return (
    <div className="space-y-5 max-w-3xl">
      <div>
        <h1 className="text-2xl font-bold text-white">Line Checker</h1>
        <p className="text-sm text-gray-400 mt-0.5">
          Pick a player to see all their PrizePicks lines, or check a custom line below.
        </p>
      </div>

      {/* Player search */}
      <div className="card space-y-3">
        <div className="space-y-1">
          <label className="text-sm text-gray-400">Player</label>
          <div className="relative">
            <Search size={14} className="absolute left-3 top-1/2 -translate-y-1/2 text-gray-500" />
            <input
              className="input w-full pl-8"
              placeholder="Search player name..."
              value={player ? player.name : search}
              onChange={e => { setSearch(e.target.value); setPlayer(null) }}
            />
          </div>
          {players?.length > 0 && !player && (
            <div className="border border-surface-600 rounded-lg overflow-hidden">
              {players.map(p => (
                <button
                  key={p.id}
                  onClick={() => { setPlayer(p); setSearch('') }}
                  className="w-full text-left px-3 py-2 text-sm hover:bg-surface-700 flex items-center justify-between"
                >
                  <span className="text-white">{p.name}</span>
                  <span className="text-xs text-gray-500">{p.team_abbr} · {p.position}</span>
                </button>
              ))}
            </div>
          )}
        </div>

        {/* Ladder — appears once player is selected */}
        {player && (
          <div>
            {ladderLoading ? (
              <p className="text-xs text-gray-500 py-3">Loading lines…</p>
            ) : ladder ? (
              <LadderTable lines={ladder.lines} playerName={ladder.player_name || player.name} />
            ) : null}
          </div>
        )}
      </div>

      {/* Manual checker */}
      <div className="card space-y-4">
        <p className="text-sm font-semibold text-gray-300">Check a custom line</p>

        <div className="grid grid-cols-3 gap-3">
          {/* Stat type */}
          <div className="space-y-1">
            <label className="text-sm text-gray-400">Stat</label>
            <div className="relative">
              <select
                className="input w-full appearance-none pr-8"
                value={stat}
                onChange={e => setStat(e.target.value)}
              >
                {STAT_TYPES.map(s => (
                  <option key={s} value={s}>{STAT_LABELS[s] || s}</option>
                ))}
              </select>
              <ChevronDown size={13} className="absolute right-2 top-1/2 -translate-y-1/2 text-gray-500 pointer-events-none" />
            </div>
          </div>

          {/* Line */}
          <div className="space-y-1">
            <label className="text-sm text-gray-400">Line</label>
            <input
              type="number"
              step="0.5"
              className="input w-full"
              placeholder="e.g. 22.5"
              value={line}
              onChange={e => setLine(e.target.value)}
            />
          </div>

          {/* Platform */}
          <div className="space-y-1">
            <label className="text-sm text-gray-400">Platform</label>
            <div className="relative">
              <select
                className="input w-full appearance-none pr-8"
                value={platform}
                onChange={e => setPlatform(e.target.value)}
              >
                {PLATFORMS.map(p => <option key={p} value={p}>{p}</option>)}
              </select>
              <ChevronDown size={13} className="absolute right-2 top-1/2 -translate-y-1/2 text-gray-500 pointer-events-none" />
            </div>
          </div>
        </div>

        <button
          onClick={() => check.mutate()}
          disabled={!canCheck || check.isPending}
          className="btn-primary w-full text-sm"
        >
          {check.isPending ? 'Checking...' : 'Check Line'}
        </button>
        {check.isError && <p className="text-xs text-red-400">{check.error?.message}</p>}
      </div>

      {/* Results table */}
      {results.length > 0 && (
        <div className="card overflow-x-auto p-0">
          <table className="w-full text-sm">
            <thead>
              <tr className="border-b border-surface-600 text-xs text-gray-500 uppercase tracking-wide">
                <th className="text-left px-4 py-3">Player</th>
                <th className="text-left px-4 py-3">Platform</th>
                <th className="text-left px-4 py-3">Stat</th>
                <th className="text-right px-4 py-3">Line</th>
                <th className="text-left px-4 py-3">Direction</th>
                <th className="text-right px-4 py-3">Prob</th>
                <th className="text-right px-4 py-3">Edge</th>
                <th className="text-center px-4 py-3">Tier</th>
                <th className="px-4 py-3" />
              </tr>
            </thead>
            <tbody>
              {results.map(r => (
                <tr key={r.id} className="border-b border-surface-700/50 hover:bg-surface-700/30 group">
                  <td className="px-4 py-3">
                    <div className="font-medium text-white">{r.player}</div>
                    <div className="text-xs text-gray-500">{r.team}</div>
                  </td>
                  <td className="px-4 py-3 text-gray-400">{r.platform}</td>
                  <td className="px-4 py-3 text-gray-300">{STAT_LABELS[r.stat] || r.stat}</td>
                  <td className="px-4 py-3 text-right font-mono text-white">{r.line}</td>
                  <td className="px-4 py-3">
                    <span className={clsx('text-xs font-semibold', r.direction === 'OVER' ? 'text-lime-400' : 'text-orange-400')}>
                      {r.direction}
                    </span>
                  </td>
                  <td className="px-4 py-3 text-right text-gray-300">{fmtProb(r.prob)}</td>
                  <td className={clsx('px-4 py-3 text-right font-semibold', r.edge > 0 ? 'text-lime-400' : 'text-gray-500')}>
                    {fmtEdge(r.edge)}
                  </td>
                  <td className="px-4 py-3 text-center">
                    <span className={clsx('text-xs font-semibold px-2 py-0.5 rounded-full border', TIER_STYLE[r.tier] || TIER_STYLE.NONE)}>
                      {TIER_LABEL[r.tier] || r.tier}
                    </span>
                  </td>
                  <td className="px-4 py-3 text-right">
                    <button
                      onClick={() => setResults(prev => prev.filter(x => x.id !== r.id))}
                      className="opacity-0 group-hover:opacity-100 text-gray-600 hover:text-red-400 transition-opacity"
                    >
                      <Trash2 size={14} />
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {results.length === 0 && !player && (
        <p className="text-sm text-gray-500 text-center py-8">Search a player above to see their full line ladder.</p>
      )}
    </div>
  )
}
