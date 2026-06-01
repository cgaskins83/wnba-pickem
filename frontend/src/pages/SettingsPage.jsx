import { useState, useEffect } from 'react'
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import { Save, Eye, EyeOff, AlertTriangle, CheckCircle, RefreshCw, Download, BarChart2, Brain } from 'lucide-react'
import { fmtTime } from '../utils/format'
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
  const [udEmail, setUdEmail] = useState('')
  const [udPassword, setUdPassword] = useState('')
  const [showUdPassword, setShowUdPassword] = useState(false)
  const [udCredsSaved, setUdCredsSaved] = useState(false)
  const [udToken, setUdToken] = useState('')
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

  const saveUdCreds = useMutation({
    mutationFn: () => api.updateUDCreds(udEmail, udPassword),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['ud-status'] })
      setUdCredsSaved(true)
      setUdPassword('')
      setTimeout(() => setUdCredsSaved(false), 3000)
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
  const udCookieStatus  = udStatus?.underdog_cookie_status
  const lastUdFetch     = udStatus?.last_ud_fetch
  const udHasCreds      = udStatus?.has_credentials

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
                    ? 'bg-brand-500/20 border-brand-400 text-brand-400'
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
          <p className="text-xs text-gray-500">Last successful fetch: {fmtTime(lastFetch)}</p>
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

      {/* Underdog Fantasy */}
      <div className="card space-y-4">
        <div className="flex items-center justify-between">
          <h2 className="text-base font-semibold text-white">Underdog Fantasy</h2>
          {udHasCreds && (
            <span className="flex items-center gap-1.5 text-xs text-emerald-400">
              <CheckCircle size={12} /> Auto-login enabled
            </span>
          )}
          {!udHasCreds && udCookieStatus === 'active' && (
            <span className="flex items-center gap-1.5 text-xs text-amber-400">
              Manual token
            </span>
          )}
          {!udHasCreds && (!udCookieStatus || udCookieStatus === 'missing') && (
            <span className="flex items-center gap-1.5 text-xs text-amber-400">
              <AlertTriangle size={12} /> Not configured
            </span>
          )}
        </div>

        {lastUdFetch && (
          <p className="text-xs text-gray-500">Last fetch: {fmtTime(lastUdFetch)}</p>
        )}

        {/* Auto-login (recommended) */}
        <div className="space-y-3">
          <p className="text-xs text-gray-400 font-medium">Auto-login <span className="text-emerald-400">(recommended)</span></p>
          <p className="text-xs text-gray-500">Enter your Underdog email and password once. The app logs in automatically on every fetch — no manual token needed.</p>

          <div className="space-y-1">
            <label className="text-sm text-gray-400">Email</label>
            <input
              type="email"
              className="input w-full text-sm"
              placeholder="your@email.com"
              value={udEmail}
              onChange={e => setUdEmail(e.target.value)}
            />
          </div>

          <div className="space-y-1">
            <label className="text-sm text-gray-400">Password</label>
            <div className="relative">
              <input
                type={showUdPassword ? 'text' : 'password'}
                className="input w-full text-sm pr-10"
                placeholder="••••••••"
                value={udPassword}
                onChange={e => setUdPassword(e.target.value)}
              />
              <button
                type="button"
                onClick={() => setShowUdPassword(s => !s)}
                className="absolute top-2 right-2 text-gray-500 hover:text-gray-300"
              >
                {showUdPassword ? <EyeOff size={14} /> : <Eye size={14} />}
              </button>
            </div>
          </div>

          <button
            onClick={() => saveUdCreds.mutate()}
            disabled={!udEmail || !udPassword || saveUdCreds.isPending}
            className="btn-primary flex items-center gap-2 text-sm"
          >
            <Save size={14} />
            {saveUdCreds.isPending ? 'Saving...' : 'Save Credentials'}
          </button>
          {udCredsSaved && <p className="text-xs text-emerald-400">Credentials saved. Fetches will auto-login from now on.</p>}
          {saveUdCreds.isError && <p className="text-xs text-red-400">{saveUdCreds.error?.message}</p>}
        </div>

        {/* Bookmarklet — 1-click token capture */}
        <div className="border-t border-surface-600 pt-4 space-y-3">
          <p className="text-xs text-gray-400 font-medium">1-click token capture <span className="text-brand-400">(easiest)</span></p>
          <p className="text-xs text-gray-500">
            Drag the button to your bookmarks bar (once). Then each session: go to Underdog, click the bookmark → "Active!" →
            click any player or navigate to another section (do NOT refresh) → "Token sent!" → fetch Underdog on your board.
          </p>
          <UnderdogBookmarklet />
        </div>

        {/* Manual token fallback */}
        <div className="border-t border-surface-600 pt-4 space-y-3">
          <p className="text-xs text-gray-400 font-medium">Manual token fallback</p>
          <p className="text-xs text-gray-500">DevTools → Network → any Underdog request → Authorization header value.</p>
          <div className="flex gap-2">
            <input
              type="password"
              className="input flex-1 text-xs font-mono"
              placeholder="Paste Bearer token here..."
              value={udToken}
              onChange={e => setUdToken(e.target.value)}
            />
            <button
              onClick={() => saveUdToken.mutate()}
              disabled={!udToken || saveUdToken.isPending}
              className="btn-primary flex items-center gap-2 text-sm px-3"
            >
              <Save size={14} />
            </button>
          </div>
          {udTokenSaved && <p className="text-xs text-emerald-400">Token saved.</p>}
        </div>
      </div>

      {/* Daily Controls */}
      <DailyControls />

      {/* Model Versions */}
      <ModelVersionsPanel />

      {/* How-to guide */}
      <div className="card bg-surface-700/30 text-xs text-gray-400 space-y-1.5">
        <p className="font-semibold text-gray-300">Daily workflow</p>
        <ol className="list-decimal list-inside space-y-1">
          <li>Paste your PrizePicks cookie above each morning</li>
          <li>Set your Underdog credentials once — auto-login handles the rest</li>
          <li>Hit <strong className="text-gray-300">Fetch PrizePicks Lines</strong> then <strong className="text-gray-300">Fetch Underdog Lines</strong></li>
          <li>Check the PrizePicks + Underdog boards for Tier A/B picks</li>
          <li>After games end, hit <strong className="text-gray-300">Sync Scores</strong> then <strong className="text-gray-300">Settle Results</strong></li>
          <li>2am ET: scores and reconciliation run automatically</li>
        </ol>
      </div>
    </div>
  )
}

function UnderdogBookmarklet() {
  const apiBase = import.meta.env.VITE_API_URL || window.location.origin

  const code = `(function(){var A='${apiBase}',sent=false;function send(tok){if(sent)return;sent=true;fetch(A+'/api/underdog/token',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({token:tok})}).then(function(){alert('✅ Token sent! Go fetch Underdog on your board.');}).catch(function(e){alert('Failed: '+e);});}var of=window.fetch;window.fetch=function(u,p){p=p||{};var h=p.headers||{},a;if(h instanceof Headers){a=h.get('Authorization');}else{a=h['Authorization']||h['authorization']||'';}if(a&&a.startsWith('Bearer ')&&String(u).includes('underdogfantasy.com')){send(a.replace('Bearer ','').trim());}return of.apply(this,arguments);};var ox=XMLHttpRequest.prototype.open,os=XMLHttpRequest.prototype.setRequestHeader;XMLHttpRequest.prototype.setRequestHeader=function(n,v){if(n.toLowerCase()==='authorization'&&v.startsWith('Bearer ')){send(v.replace('Bearer ','').trim());}return os.apply(this,arguments);};alert('🏀 Active! Now click on any player or navigate to another section in Underdog. Do NOT refresh.');})();`

  return (
    <div className="flex items-center gap-3 p-3 rounded-lg bg-surface-700/50 border border-surface-600">
      <a
        href={`javascript:${code}`}
        onClick={e => e.preventDefault()}
        draggable
        className="shrink-0 px-3 py-1.5 rounded-md bg-brand-500 text-white text-xs font-semibold cursor-grab active:cursor-grabbing select-none shadow-[0_0_8px_rgba(255,107,53,0.3)]"
        title="Drag this to your bookmarks bar"
      >
        🏀 UD Token
      </a>
      <p className="text-xs text-gray-400">← Drag to bookmarks bar. Click it once when on the Underdog site.</p>
    </div>
  )
}

function DailyControls() {
  const [statuses, setStatuses] = useState({})
  const [trainingStarted, setTrainingStarted] = useState(false)

  async function run(key, fn) {
    setStatuses(s => ({ ...s, [key]: 'loading' }))
    try {
      const result = await fn()
      if (key === 'train' && result?.status === 'already_running') {
        setStatuses(s => ({ ...s, [key]: 'busy' }))
        setTimeout(() => setStatuses(s => ({ ...s, [key]: null })), 5000)
        return
      }
      setStatuses(s => ({ ...s, [key]: 'done' }))
      if (key === 'train') {
        setTrainingStarted(true)
        setTimeout(() => setStatuses(s => ({ ...s, [key]: null })), 5000)
      } else {
        setTimeout(() => setStatuses(s => ({ ...s, [key]: null })), 4000)
      }
    } catch (e) {
      setStatuses(s => ({ ...s, [key]: 'error' }))
      setTimeout(() => setStatuses(s => ({ ...s, [key]: null })), 4000)
    }
  }

  const btn = (key) => {
    const s = statuses[key]
    if (s === 'loading') return 'opacity-60 cursor-wait'
    if (s === 'done')    return 'border-emerald-500/50 text-emerald-400'
    if (s === 'busy')    return 'border-amber-500/50 text-amber-400'
    if (s === 'error')   return 'border-red-500/50 text-red-400'
    return 'border-surface-600 text-gray-300 hover:border-brand-500 hover:text-brand-400'
  }

  const label = (key, idle) => {
    const s = statuses[key]
    if (s === 'loading') return key === 'train' ? 'Starting...' : 'Running...'
    if (s === 'done')    return key === 'train' ? 'Training started ✓' : 'Done ✓'
    if (s === 'busy')    return 'Already training — please wait'
    if (s === 'error')   return 'Failed ✗'
    return idle
  }

  return (
    <div className="card space-y-4">
      <h2 className="text-base font-semibold text-white">Daily Controls</h2>

      <div className="space-y-3">
        {/* Model */}
        <div>
          <p className="text-xs text-gray-500 mb-2">Model — train before first use or weekly. Takes ~2–5 min in background.</p>
          <button
            onClick={() => run('train', api.trainSync)}
            disabled={statuses.train === 'loading'}
            className={`w-full flex items-center gap-2 px-4 py-3 rounded-lg border text-sm font-medium transition-colors ${btn('train')}`}
          >
            <Brain size={14} className={statuses.train === 'loading' ? 'animate-pulse' : ''} />
            {label('train', 'Train Model')}
          </button>
        </div>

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

const STAT_ORDER = ['PTS', 'REB', 'AST', 'STL', 'BLK', '3PM', 'PRA', 'PR', 'PA']

function ModelVersionsPanel() {
  const [isPolling, setIsPolling] = useState(false)
  const [prevTimestamps, setPrevTimestamps] = useState({})
  const [newlyTrained, setNewlyTrained] = useState(new Set())

  const { data: models, dataUpdatedAt } = useQuery({
    queryKey: ['models'],
    queryFn: api.getModels,
    refetchInterval: isPolling ? 6000 : false,
    staleTime: 0,
  })

  // Detect freshly-trained models by comparing trained_at timestamps
  useEffect(() => {
    if (!models || !isPolling) return
    const updated = new Set()
    for (const [stat, meta] of Object.entries(models)) {
      if (meta?.trained_at && prevTimestamps[stat] && meta.trained_at !== prevTimestamps[stat]) {
        updated.add(stat)
      }
    }
    if (updated.size > 0) {
      setNewlyTrained(prev => new Set([...prev, ...updated]))
      // Check if all stats have trained
      const allDone = STAT_ORDER.every(s => models[s]?.trained_at && (
        updated.has(s) || newlyTrained.has(s) || prevTimestamps[s] === models[s]?.trained_at
      ))
      if (updated.size >= 3) setIsPolling(false) // stop once several complete
    }
    // Update snapshot
    const snap = {}
    for (const [stat, meta] of Object.entries(models)) {
      snap[stat] = meta?.trained_at
    }
    setPrevTimestamps(snap)
  }, [dataUpdatedAt])

  function startPolling() {
    if (!models) return
    const snap = {}
    for (const [stat, meta] of Object.entries(models)) {
      snap[stat] = meta?.trained_at
    }
    setPrevTimestamps(snap)
    setNewlyTrained(new Set())
    setIsPolling(true)
    // Auto-stop after 10 minutes
    setTimeout(() => setIsPolling(false), 10 * 60 * 1000)
  }

  const hasModels = models && STAT_ORDER.some(s => models[s]?.trained_at)

  return (
    <div className="card space-y-3">
      <div className="flex items-center justify-between">
        <h2 className="text-base font-semibold text-white">Model Versions</h2>
        <div className="flex items-center gap-2">
          {isPolling && (
            <span className="flex items-center gap-1.5 text-xs text-amber-400 animate-pulse">
              <RefreshCw size={11} className="animate-spin" /> Watching for updates...
            </span>
          )}
          <button
            onClick={startPolling}
            disabled={isPolling}
            className="text-xs text-brand-400 hover:text-brand-300 disabled:opacity-40"
          >
            {isPolling ? 'Polling...' : 'Watch for updates'}
          </button>
        </div>
      </div>

      {!hasModels && (
        <p className="text-xs text-gray-500">No trained models found. Hit Train Model above to train.</p>
      )}

      {hasModels && (
        <div className="grid grid-cols-3 gap-2">
          {STAT_ORDER.map(stat => {
            const meta = models?.[stat]
            const isNew = newlyTrained.has(stat)
            if (!meta?.trained_at) return (
              <div key={stat} className="rounded-lg bg-surface-700/40 border border-surface-600 p-2.5 space-y-0.5 opacity-50">
                <p className="text-xs font-semibold text-gray-400">{stat}</p>
                <p className="text-xs text-gray-600">Not trained</p>
              </div>
            )
            return (
              <div
                key={stat}
                className={`rounded-lg border p-2.5 space-y-0.5 transition-colors ${
                  isNew
                    ? 'bg-emerald-900/20 border-emerald-500/40'
                    : 'bg-surface-700/40 border-surface-600'
                }`}
              >
                <div className="flex items-center justify-between">
                  <p className="text-xs font-semibold text-white">{stat}</p>
                  {isNew && <span className="text-xs text-emerald-400">new</span>}
                </div>
                <p className="text-xs text-gray-400">MAE {meta.cv_mae ?? '—'}</p>
                <p className="text-xs text-gray-500">{meta.rows ?? '?'} rows</p>
                <p className="text-xs text-gray-600 truncate" title={meta.trained_at}>
                  {meta.trained_at ? meta.trained_at.slice(0, 16).replace('T', ' ') : '—'}
                </p>
              </div>
            )
          })}
        </div>
      )}

      <p className="text-xs text-gray-600">
        After clicking Train Model above, click "Watch for updates" to see timestamps change as each stat trains.
      </p>
    </div>
  )
}
