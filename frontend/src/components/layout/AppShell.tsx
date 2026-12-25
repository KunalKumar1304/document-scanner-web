import { useState } from 'react'
import { Outlet } from 'react-router'
import { useHealthStatus } from '../../hooks/useHealthStatus'
import ToastContainer from '../ui/ToastContainer'
import Header from './Header'
import SystemStatusPanel from './SystemStatusPanel'

const SYSTEM_STATUS_PANEL_ID = 'system-status-panel'

export default function AppShell() {
  const healthState = useHealthStatus()
  const [statusPanelOpen, setStatusPanelOpen] = useState(false)

  return (
    <div className="flex min-h-screen flex-col bg-slate-50 text-slate-900 dark:bg-slate-950 dark:text-slate-100">
      <a
        href="#main-content"
        className="sr-only fixed top-2 left-2 z-50 rounded-lg bg-blue-600 px-4 py-2 text-sm font-medium text-white focus:not-sr-only focus:outline-2 focus:outline-offset-2 focus:outline-slate-900 dark:focus:outline-white"
      >
        Skip to main content
      </a>

      <Header
        livenessStatus={healthState.livenessStatus}
        readinessStatus={healthState.readinessStatus}
        statusPanelOpen={statusPanelOpen}
        onToggleStatusPanel={() => setStatusPanelOpen((prev) => !prev)}
        statusPanelId={SYSTEM_STATUS_PANEL_ID}
      />

      {statusPanelOpen && (
        <SystemStatusPanel
          id={SYSTEM_STATUS_PANEL_ID}
          state={healthState}
          onClose={() => setStatusPanelOpen(false)}
        />
      )}

      <main
        id="main-content"
        tabIndex={-1}
        className="mx-auto w-full max-w-7xl flex-1 px-4 py-6 focus:outline-none sm:px-6 lg:px-8"
      >
        <Outlet />
      </main>

      <footer className="border-t border-slate-200 bg-white dark:border-slate-800 dark:bg-slate-900">
        <div className="mx-auto w-full max-w-7xl px-4 py-4 text-xs leading-relaxed text-slate-600 sm:px-6 lg:px-8 dark:text-slate-300">
          <p>
            Images are sent to the configured Document Scanner backend for
            processing. The Phase 5 frontend does not directly call external AI
            or third-party services. Any downstream processing depends on the
            backend deployment and configuration.
          </p>
        </div>
      </footer>

      <ToastContainer />
    </div>
  )
}
