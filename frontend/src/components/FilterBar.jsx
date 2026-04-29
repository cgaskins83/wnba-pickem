import clsx from 'clsx'
import { STAT_LABELS, TIER_DISPLAY } from '../utils/format'

const TIERS_PP = ['', 'A', 'B', 'C']  // canonical tier keys

export function BoardFilterBar({ filters, onChange }) {
  const set = (k) => (e) => onChange({ ...filters, [k]: e.target.value })

  return (
    <div className="flex flex-wrap gap-2 items-center">
      <select className="input text-sm" value={filters.stat_type || ''} onChange={set('stat_type')}>
        <option value="">All Stats</option>
        {Object.entries(STAT_LABELS).map(([k, v]) => (
          <option key={k} value={k}>{v}</option>
        ))}
      </select>
      <select className="input text-sm" value={filters.tier || ''} onChange={set('tier')}>
        <option value="">All Tiers</option>
        <option value="A">Play (A-tier)</option>
        <option value="B">Monitor (B-tier)</option>
        <option value="C">Skip (C-tier)</option>
      </select>
      <input
        className="input text-sm w-28"
        placeholder="Team..."
        value={filters.team || ''}
        onChange={set('team')}
      />
      <input
        className="input text-sm w-28"
        placeholder="Position..."
        value={filters.position || ''}
        onChange={set('position')}
      />
    </div>
  )
}

export function PPFilterBar({ tier, onChange }) {
  return (
    <div className="flex gap-1.5 flex-wrap">
      {TIERS_PP.map(t => (
        <button
          key={t}
          onClick={() => onChange(t)}
          className={clsx(
            'text-sm px-3 py-1 rounded-full border transition-colors font-medium',
            tier === t
              ? t === 'A' ? 'bg-amber-500/20 border-amber-500/50 text-amber-400'
                : t === 'B' ? 'bg-emerald-500/20 border-emerald-500/50 text-emerald-400'
                : t === 'C' ? 'bg-indigo-500/20 border-indigo-500/50 text-indigo-400'
                : 'bg-brand-600/20 border-brand-500/50 text-brand-400'
              : 'border-surface-600 text-gray-400 hover:text-gray-200'
          )}
        >
          {t ? TIER_DISPLAY[t] : 'All'}
        </button>
      ))}
    </div>
  )
}
