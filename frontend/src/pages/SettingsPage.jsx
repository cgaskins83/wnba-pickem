import { useState, useEffect } from 'react'
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import { Save, Eye, EyeOff, AlertTriangle, CheckCircle, RefreshCw, Download, BarChart2 } from 'lucide-react'
import { api } from '../utils/api'

export default function SettingsPage() {
  const qc = useQueryClient()

  const { data: settings } = useQuery({ queryKey: ['settings'], queryFn: api.getSettings })
  const { data: ppStatus } = useQuery({ queryKey: ['pp-status'], queryFn: api.getPPStatus })
  const { data: udStatus } = useQuery({ queryKey: ['ud-status'], queryFn: api.getUDStatus })

  const [form, setForm] = useState({ bankroll: 1000, kelly_fraction: 0.25, alert_threshold: 8.0 })
  const [cookie, setCookie] = useState('')
  const [showCookie, setShowCookie] = useState(false)
  const [cookieSaved, setCookieSaved] = useState(false)
  const [udToken, setUdToken] = useState('')
  const [showUdToken, setShowUdToken] = useState(false)
  const [udTokenSaved, setUdTokenSaved] = useState(false)

  useEffect(() => {
    if (settings) setForm({
      bankroll: settings.bankroll || 1000,
      kelly_fraction: settings.kelly_fraction || 0.25,
      alert_threshold: settings.alert_threshold || 8.0,
    })
  }, [settings])

  const saveSettings = useMutation({
    mutationFn: () => api.updateSettings(form),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['settings'] }),
  })

  const saveCookie = useMutation({
    mutationFn: () => api.updateCookie(cookie),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['pp-status'] })
      setCookieSaved(true)
      setTimeout(() => setCookieSaved(false), 3000)
    },
  })

  const saveUdToken = useMutation({
    mutationFn: () => api.updateUDToken(udToken),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['ud-status'] })
      setUdTokenSaved(true)
      setTimeout(() => setUdTokenSaved(false), 3000)
    },
  })

  const cookieStatus = ppStatus?.['prizepicks_cookie_status']?.value
  const lastFetch = ppStatus?.['last_pp_fetch']?.value
  const udTokenStatus = udStatus?.underdog_token_status
  const lastUdFetch = udStatus?.last_ud_fetch

  return (
    <div className="max-w-xl space-y-6">
      <h1 className="text-2xl font-bold text-white">Settings</h1>

      {/* Bankroll & Kelly */}
      <div className="card space-y-4">
        <h2 className="text-base font-semibold text-white">Bankroll & Kelly</h2>

        <div className="space-y-1">
          <label className="text-sm text-gray-400">Bankroll ($)</label>
          <input
            type="number" className="input w-full"
            value={form.bankroll}
            onChange={e => setForm(f => ({ ...f, bankroll: parseFloat(e.target.value) }))}
          />
        </div>

        <div className="space-y-1">
          <label className="text-sm text-gray-400">Kelly Fraction</label>
          <div className="flex gap-2">
            {[0.25, 0.5, 1.0].map(f => (
              <button
                key={f}
                onClick={() => setForm(p => ({ ...p, kelly_fraction: f }))}
                className={`flex-1 py-2 rounded-lg text-sm font-medium border transition-colors ${
                  form.kelly_fraction === f
                    ? 'bg-brand-600/20 border-brand-500 text-brand-400'
                    : 'border-surface-600 text-gray-400 hover:border-surface-500'
                }`}
              >
                {f === 0.25 ? '1/4 Kelly' : f === 0.5 ? '1/2 Kelly' : 'Full Kelly'}
              </button>
            ))}
          </div>
        </div>

        <div className="space-y-1">
          <label className="text-sm text-gray-400">Alert threshold (edge %)</label>
          <input
            type="number" step="0.5" className="input w-full"
            value={form.alert_threshold}
            onChange={e => setForm(f => ({ ...f, alert_threshold: parseFloat(e.target.value) }))}
          />
        </div>

        <button
          onClick={() => saveSettings.mutate()}
          disabled={saveSettings.isPending}
          className="btn-primary flex items-center gap-2 text-sm"
        >
          <Save size={14} />
          {saveSettings.isPending ? 'Saving...' : 'Save Settings'}
        </button>
        {saveSettings.isSuccess && (
          <p className="text-xs text-emerald-400">Settings saved.</p>
        )}
      </div>

      {/* PrizePicks Cookie */}
      <div className="card space-y-4">
        <div className="flex items-center justify-between">
          <h2 className="text-base font-semibold text-white">PrizePicks Cookie</h2>
          {cookieStatus === 'active' && (
            <span className="flex items-center gap-1.5 text-xs text-emerald-400">
              <CheckCircle size={12} /> Active
            </span>
          )}
          {cookieStatus === 'expired' && (
            <span className="flex items-center gap-1.5 text-xs text-red-400">
              <AlertTriangle size={12} /> Expired — refresh required
            </span>
          )}
          {cookieStatus === 'missing' && (
            <span className="flex items-center gap-1.5 text-xs text-amber-400">
              <AlertTriangle size={12} /> Not set
            </span>
          )}
        </div>

        <p className="text-xs text-gray-500">
          Open PrizePicks in your browser → DevTools → Application → Cookies → copy the full cookie string.
          Paste it here daily before the 9am ET fetch.
        </p>

        {lastFetch && (
          <p className="text-xs text-gray-500">Last successful fetch: {new Date(lastFetch).toLocaleString()}</p>
        )}

        <div className="space-y-1">
          <label className="text-sm text-gray-400">Cookie String</label>
          <div className="relative">
            <textarea
              className="input w-full font-mono text-xs h-24 resize-none pr-10"
              placeholder="Paste cookie string here..."
              value={showCookie ? cookie : cookie.replace(/./g, '•')}
              onChange={e => setCookie(e.target.value)}
              onFocus={() => setShowCookie(true)}
            />
            <button
              type="button"
              onClick={() => setShowCookie(s => !s)}
              className="absolute top-2 right-2 text-gray-500 hover:text-gray-300"
            >
              {showCookie ? <EyeOff size={14} /> : <Eye size={14} />}
            </button>
          </div>
        </div>

        <button
          onClick={() => saveCookie.mutate()}
          disabled={!cookie || saveCookie.isPending}
          className="btn-primary flex items-center gap-2 text-sm"
        >
          <Save size={14} />
          {saveCookie.isPending ? 'Saving...' : 'Update Cookie'}
        </button>
        {cookieSaved && <p className="text-xs text-emerald-400">Cookie updated. Next fetch will use this cookie.</p>}
        {saveCookie.isError && <p className="text-xs text-red-400">{saveCookie.error?.message}</p>}
      </div>

      {/* Underdog Fantasy Token */}
      <div className="card space-y-4">
        <div className="flex items-center justify-between">
          <h2 className="text-base font-semibold text-white">Underdog Fantasy Token</h2>
          {udTokenStatus === 'active' && (
            <span className="flex items-center gap-1.5 text-xs text-emerald-400">
              <CheckCircle size={12} /> Active
            </span>
          )}
          {udTokenStatus === 'expired' && (
            <span className="flex items-center gap-1.5 text-xs text-red-400">
              <AlertTriangle size={12} /> Expired — refresh required
            </span>
          )}
          {udTokenStatus === 'missing' && (
            <span className="flex items-center gap-1.5 text-xs text-amber-400">
              <AlertTriangle size={12} /> Not set
            </span>
          )}
        </div>

        <p className="text-xs text-gray-500">
          Open Underdog Fantasy in your browser → DevTools → Network → any request → copy the{' '}
          <code className="text-gray-300">authorization</code> header value (the part after "Bearer ").
          Token expires in ~10 min — refresh right before fetching.
        </p>

        {lastUdFetch && (
          <p className="text-xs text-gray-500">Last fetch: {new Date(lastUdFetch).toLocaleString()}</p>
        )}

        <div className="space-y-1">
          <label className="text-sm text-gray-400">Bearer Token</label>
          <div className="relative">
            <textarea
              className="input w-full font-mono text-xs h-24 resize-none pr-10"
              placeholder="Paste Bearer token here..."
              value={showUdToken ? udToken : udToken.replace(/./g, '•')}
              onChange={e => setUdToken(e.target.value)}
              onFocus={() => setShowUdToken(true)}
            />
            <button
              type="button"
              onClick={() => setShowUdToken(s => !s)}
              className="absolute top-2 right-2 text-gray-500 hover:text-gray-300"
            >
              {showUdToken ? <EyeOff size={14} /> : <Eye size={14} />}
            </button>
          </div>
        </div>

        <button
          onClick={() => saveUdToken.mutate()}
          disabled={!udToken || saveUdToken.isPending}
          className="btn-primary flex items-center gap-2 text-sm"
        >
          <Save size={14} />
          {saveUdToken.isPending ? 'Saving...' : 'Update Token'}
        </button>
        {udTokenSaved && <p className="text-xs text-emerald-400">Token updated. Fetch Underdog to pull lines.</p>}
        {saveUdToken.isError && <p className="text-xs text-red-400">{saveUdToken.error?.message}</p>}
      </div>

      {/* Daily Controls */}
      <DailyControls />

      {/* How-to guide */}
      <div className="card bg-surface-700/30 text-xs text-gray-400 space-y-1.5">
        <p className="font-semibold text-gray-300">Daily workflow</p>
        <ol className="list-decimal list-inside space-y-1">
          <li>Paste your PrizePicks cookie above each morning</li>
          <li>Paste your Underdog Bearer token (grab fresh from DevTools right before fetching)</li>
          <li>Hit <strong className="text-gray-300">Fetch PrizePicks Lines</strong> then <strong className="text-gray-300">Fetch Underdog Lines</strong></li>
          <li>Check the PrizePicks + Underdog boards for Tier A/B picks</li>
          <li>After games end, hit <strong className="text-gray-300">Sync Scores</strong> then <strong className="text-gray-300">Settle Results</strong></li>
          <li>2am ET: scores and reconciliation run automatically</li>
        </ol>
      </div>
    </div>
  )
}

function DailyControls() {
  const [statuses, setStatuses] = useState({})

  async function run(key, fn) {
    setStatuses(s => ({ ...s, [key]: 'loading' }))
    try {
      await fn()
      setStatuses(s => ({ ...s, [key]: 'done' }))
      setTimeout(() => setStatuses(s => ({ ...s, [key]: null })), 4000)
    } catch (e) {
      setStatuses(s => ({ ...s, [key]: 'error' }))
      setTimeout(() => setStatuses(s => ({ ...s, [key]: null })), 4000)
    }
  }

  const btn = (key) => {
    const s = statuses[key]
    if (s === 'loading') return 'opacity-60 cursor-wait'
    if (s === 'done')    return 'border-emerald-500/50 text-emerald-400'
    if (s === 'error')   return 'border-red-500/50 text-red-400'
    return 'border-surface-600 text-gray-300 hover:border-brand-500 hover:text-brand-400'
  }

  const label = (key, idle) => {
    const s = statuses[key]
    if (s === 'loading') return 'Running...'
    if (s === 'done')    return 'Done ✓'
    if (s === 'error')   return 'Failed ✗'
    return idle
  }

  return (
    <div className="card space-y-4">
      <h2 className="text-base font-semibold text-white">Daily Controls</h2>

      <div className="space-y-3">
        {/* Morning */}
        <div>
          <p className="text-xs text-gray-500 mb-2">Morning — before games</p>
          <div className="space-y-2">
            <button
              onClick={() => run('fetch', api.fetchPrizePicks)}
              disabled={statuses.fetch === 'loading'}
              className={`w-full flex items-center gap-2 px-4 py-3 rounded-lg border text-sm font-medium transition-colors ${btn('fetch')}`}
            >
              <RefreshCw size={14} className={statuses.fetch === 'loading' ? 'animate-spin' : ''} />
              {label('fetch', 'Fetch PrizePicks Lines')}
            </button>
            <button
              onClick={() => run('underdog', api.fetchUnderdog)}
              disabled={statuses.underdog === 'loading'}
              className={`w-full flex items-center gap-2 px-4 py-3 rounded-lg border text-sm font-medium transition-colors ${btn('underdog')}`}
            >
              <RefreshCw size={14} className={statuses.underdog === 'loading' ? 'animate-spin' : ''} />
              {label('underdog', 'Fetch Underdog Lines')}
            </button>
          </div>
        </div>

        {/* After games */}
        <div>
          <p className="text-xs text-gray-500 mb-2">After games end</p>
          <div className="space-y-2">
            <button
              onClick={() => run('scores', api.syncScores)}
              disabled={statuses.scores === 'loading'}
              className={`w-full flex items-center gap-2 px-4 py-3 rounded-lg border text-sm font-medium transition-colors ${btn('scores')}`}
            >
              <Download size={14} className={statuses.scores === 'loading' ? 'animate-spin' : ''} />
              {label('scores', 'Sync Scores from ESPN')}
            </button>
            <button
              onClick={() => run('settle', api.settleResults)}
              disabled={statuses.settle === 'loading'}
              className={`w-full flex items-center gap-2 px-4 py-3 rounded-lg border text-sm font-medium transition-colors ${btn('settle')}`}
            >
              <BarChart2 size={14} />
              {label('settle', 'Settle Results')}
            </button>
          </div>
        </div>
      </div>
    </div>
  )
}
