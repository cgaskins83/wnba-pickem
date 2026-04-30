import { Routes, Route, NavLink } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'
import { LayoutDashboard, Trophy, TrendingUp, Activity, Settings, AlertTriangle, CheckSquare } from 'lucide-react'
import { api } from './utils/api'
import BoardPage from './pages/BoardPage'
import PrizePicksPage from './pages/PrizePicksPage'
import LineCheckerPage from './pages/LineCheckerPage'
import TrackerPage from './pages/TrackerPage'
import ModelHealthPage from './pages/ModelHealthPage'
import SettingsPage from './pages/SettingsPage'
import SlateBuilderPage from './pages/SlateBuilderPage'

const NAV = [
  { to: '/', label: "Today's Board", icon: LayoutDashboard },
  { to: '/prizepicks', label: 'PrizePicks', icon: Trophy },
  { to: '/checker', label: 'Line Checker', icon: CheckSquare },
  { to: '/slate', label: 'Slate Builder', icon: TrendingUp },
  { to: '/tracker', label: 'Tracker', icon: Activity },
  { to: '/health', label: 'Model Health', icon: AlertTriangle },
  { to: '/settings', label: 'Settings', icon: Settings },
]

export default function App() {
  const { data: ppStatus } = useQuery({
    queryKey: ['pp-status'],
    queryFn: api.getPPStatus,
    refetchInterval: 60_000,
  })

  const cookieExpired = ppStatus?.['prizepicks_cookie_status']?.value === 'expired'

  return (
    <div className="min-h-screen flex flex-col">
      {/* Cookie warning banner */}
      {cookieExpired && (
        <div className="bg-red-900/80 border-b border-red-500/40 text-red-200 text-sm py-2 px-4 flex items-center gap-2">
          <AlertTriangle size={14} className="text-red-400 shrink-0" />
          PrizePicks cookie has expired. Go to{' '}
          <a href="/settings" className="underline text-red-300">Settings</a>{' '}
          to refresh your cookie.
        </div>
      )}

      {/* Top nav */}
      <nav className="bg-surface-800 border-b border-surface-600 px-4 py-3 flex items-center gap-1 flex-wrap">
        <span className="font-bold text-brand-400 text-lg mr-4">WNBA Pick'em</span>
        {NAV.map(({ to, label, icon: Icon }) => (
          <NavLink
            key={to}
            to={to}
            end={to === '/'}
            className={({ isActive }) =>
              `flex items-center gap-1.5 text-sm px-3 py-1.5 rounded-lg transition-colors ${
                isActive
                  ? 'bg-brand-600/20 text-brand-400'
                  : 'text-gray-400 hover:text-gray-200 hover:bg-surface-700'
              }`
            }
          >
            <Icon size={15} />
            {label}
          </NavLink>
        ))}
      </nav>

      {/* Page content */}
      <main className="flex-1 p-4 max-w-7xl mx-auto w-full">
        <Routes>
          <Route path="/" element={<BoardPage />} />
          <Route path="/prizepicks" element={<PrizePicksPage />} />
          <Route path="/checker" element={<LineCheckerPage />} />
          <Route path="/slate" element={<SlateBuilderPage />} />
          <Route path="/tracker" element={<TrackerPage />} />
          <Route path="/health" element={<ModelHealthPage />} />
          <Route path="/settings" element={<SettingsPage />} />
        </Routes>
      </main>
    </div>
  )
}
