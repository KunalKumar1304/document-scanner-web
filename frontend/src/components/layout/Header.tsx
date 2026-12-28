import { Link, NavLink } from 'react-router'
import type {
  LivenessStatus,
  ReadinessStatus,
} from '../../hooks/useHealthStatus'
import { cn } from '../../utils/cn'
import StatusBadge, { type StatusBadgeTone } from '../ui/StatusBadge'
import ThemeToggle from '../ui/ThemeToggle'

export interface HeaderProps {
  livenessStatus: LivenessStatus
  readinessStatus: ReadinessStatus
  statusPanelOpen: boolean
  onToggleStatusPanel: () => void
  statusPanelId: string
}

function getHeaderBadge(
  livenessStatus: LivenessStatus,
  readinessStatus: ReadinessStatus,
): { tone: StatusBadgeTone; label: string } {
  if (livenessStatus === 'checking') {
    return { tone: 'checking', label: 'Checking' }
  }
  if (livenessStatus === 'unavailable') {
    return { tone: 'unavailable', label: 'Unavailable' }
  }
  if (readinessStatus === 'ready') {
    return { tone: 'ready', label: 'Connected · Ready' }
  }
  if (readinessStatus === 'not_ready') {
    return { tone: 'not_ready', label: 'Connected · Not ready' }
  }
  if (readinessStatus === 'error') {
    return { tone: 'error', label: 'Connected · Status error' }
  }
  return { tone: 'connected', label: 'Connected' }
}

export default function Header({
  livenessStatus,
  readinessStatus,
  statusPanelOpen,
  onToggleStatusPanel,
  statusPanelId,
}: HeaderProps) {
  const badge = getHeaderBadge(livenessStatus, readinessStatus)

  return (
    <header className="border-b border-slate-200 bg-white/95 backdrop-blur dark:border-slate-800 dark:bg-slate-900/95">
      <div className="mx-auto flex w-full max-w-7xl flex-wrap items-center justify-between gap-x-4 gap-y-2 px-4 py-3 sm:px-6 lg:px-8">
        <div className="flex min-w-0 items-center gap-3 sm:gap-5">
          <Link
            to="/"
            className="inline-flex min-h-11 items-center gap-2.5 rounded-lg pr-1 text-slate-900 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-blue-600 dark:text-slate-100 dark:focus-visible:outline-blue-400"
          >
            <span
              aria-hidden="true"
              className="inline-flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-blue-600 text-white"
            >
              <svg
                viewBox="0 0 20 20"
                fill="none"
                stroke="currentColor"
                strokeWidth={1.75}
                className="h-5 w-5"
              >
                <path
                  strokeLinecap="round"
                  strokeLinejoin="round"
                  d="M3.5 6.5V5a1.5 1.5 0 0 1 1.5-1.5h1.5M13.5 3.5H15A1.5 1.5 0 0 1 16.5 5v1.5M16.5 13.5V15a1.5 1.5 0 0 1-1.5 1.5h-1.5M6.5 16.5H5A1.5 1.5 0 0 1 3.5 15v-1.5M6.5 10h7"
                />
              </svg>
            </span>
            <span className="truncate text-base font-bold tracking-tight sm:text-lg">
              Document Scanner
            </span>
          </Link>

          <nav aria-label="Primary navigation" className="hidden gap-1 sm:flex">
            <NavLink
              to="/"
              end
              className={({ isActive }) =>
                cn(
                  'inline-flex min-h-11 items-center rounded-lg px-3 text-sm font-medium transition-colors',
                  'focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-blue-600 dark:focus-visible:outline-blue-400',
                  isActive
                    ? 'bg-blue-50 text-blue-700 dark:bg-blue-950/70 dark:text-blue-300'
                    : 'text-slate-600 hover:bg-slate-100 hover:text-slate-900 dark:text-slate-300 dark:hover:bg-slate-800 dark:hover:text-slate-100',
                )
              }
            >
              Single Scan
            </NavLink>
            <NavLink
              to="/batch"
              className={({ isActive }) =>
                cn(
                  'inline-flex min-h-11 items-center rounded-lg px-3 text-sm font-medium transition-colors',
                  'focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-blue-600 dark:focus-visible:outline-blue-400',
                  isActive
                    ? 'bg-blue-50 text-blue-700 dark:bg-blue-950/70 dark:text-blue-300'
                    : 'text-slate-600 hover:bg-slate-100 hover:text-slate-900 dark:text-slate-300 dark:hover:bg-slate-800 dark:hover:text-slate-100',
                )
              }
            >
              Batch &amp; Multi-Page
            </NavLink>
          </nav>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={onToggleStatusPanel}
            aria-expanded={statusPanelOpen}
            aria-controls={statusPanelId}
            aria-label={`System status: ${badge.label}. ${statusPanelOpen ? 'Hide' : 'Show'} diagnostics.`}
            className={cn(
              'inline-flex min-h-11 cursor-pointer items-center gap-1.5 rounded-lg border border-transparent px-1.5 transition-colors hover:bg-slate-100 dark:hover:bg-slate-800',
              'focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-blue-600 dark:focus-visible:outline-blue-400',
            )}
          >
            <StatusBadge tone={badge.tone} label={badge.label} />
            <svg
              viewBox="0 0 20 20"
              fill="currentColor"
              aria-hidden="true"
              focusable="false"
              className={cn(
                'h-4 w-4 text-slate-500 transition-transform motion-reduce:transition-none dark:text-slate-400',
                statusPanelOpen && 'rotate-180',
              )}
            >
              <path
                fillRule="evenodd"
                d="M5.22 8.22a.75.75 0 0 1 1.06 0L10 11.94l3.72-3.72a.75.75 0 1 1 1.06 1.06l-4.25 4.25a.75.75 0 0 1-1.06 0L5.22 9.28a.75.75 0 0 1 0-1.06Z"
                clipRule="evenodd"
              />
            </svg>
          </button>

          <ThemeToggle />
        </div>
      </div>

      <nav
        aria-label="Mobile navigation"
        className="flex flex-wrap gap-1 border-t border-slate-100 px-4 py-1 sm:hidden dark:border-slate-800"
      >
        <NavLink
          to="/"
          end
          className={({ isActive }) =>
            cn(
              'inline-flex min-h-11 items-center rounded-lg px-3 text-sm font-medium transition-colors',
              'focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-blue-600 dark:focus-visible:outline-blue-400',
              isActive
                ? 'bg-blue-50 text-blue-700 dark:bg-blue-950/70 dark:text-blue-300'
                : 'text-slate-600 hover:bg-slate-100 hover:text-slate-900 dark:text-slate-300 dark:hover:bg-slate-800 dark:hover:text-slate-100',
            )
          }
        >
          Single Scan
        </NavLink>
        <NavLink
          to="/batch"
          className={({ isActive }) =>
            cn(
              'inline-flex min-h-11 items-center rounded-lg px-3 text-sm font-medium transition-colors',
              'focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-blue-600 dark:focus-visible:outline-blue-400',
              isActive
                ? 'bg-blue-50 text-blue-700 dark:bg-blue-950/70 dark:text-blue-300'
                : 'text-slate-600 hover:bg-slate-100 hover:text-slate-900 dark:text-slate-300 dark:hover:bg-slate-800 dark:hover:text-slate-100',
            )
          }
        >
          Batch &amp; Multi-Page
        </NavLink>
      </nav>
    </header>
  )
}
