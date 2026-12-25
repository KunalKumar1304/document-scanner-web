import type { HealthAndReadinessState } from '../../hooks/useHealthStatus'
import type { CapabilityStatus } from '../../types/api'
import Alert from '../ui/Alert'
import Button from '../ui/Button'
import Card from '../ui/Card'
import StatusBadge, { type StatusBadgeTone } from '../ui/StatusBadge'

export interface SystemStatusPanelProps {
  id: string
  state: HealthAndReadinessState
  onClose: () => void
}

function getLivenessBadge(status: HealthAndReadinessState['livenessStatus']): {
  tone: StatusBadgeTone
  label: string
} {
  switch (status) {
    case 'connected':
      return { tone: 'connected', label: 'Connected' }
    case 'unavailable':
      return { tone: 'unavailable', label: 'Unavailable' }
    default:
      return { tone: 'checking', label: 'Checking' }
  }
}

function getReadinessBadge(
  status: HealthAndReadinessState['readinessStatus'],
): { tone: StatusBadgeTone; label: string } {
  switch (status) {
    case 'ready':
      return { tone: 'ready', label: 'Ready (HTTP 200)' }
    case 'not_ready':
      return { tone: 'not_ready', label: 'Not ready (HTTP 503)' }
    case 'error':
      return { tone: 'error', label: 'Probe error' }
    default:
      return { tone: 'checking', label: 'Checking' }
  }
}

function formatBoolean(value: boolean): string {
  return value ? 'Yes' : 'No'
}

function formatTimestamp(iso: string): string {
  const date = new Date(iso)
  if (Number.isNaN(date.getTime())) {
    return iso
  }
  return date.toLocaleTimeString([], {
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
  })
}

function CapabilityRow({
  name,
  capability,
}: {
  name: string
  capability: CapabilityStatus
}) {
  return (
    <li className="flex flex-col gap-1 rounded-md border border-slate-200 bg-slate-50 px-3 py-2 text-xs dark:border-slate-700 dark:bg-slate-800/60">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <span className="font-semibold text-slate-900 dark:text-slate-100">
          {name}
          <span className="ml-1.5 font-normal text-slate-600 dark:text-slate-400">
            ({capability.mandatory ? 'mandatory' : 'optional'})
          </span>
        </span>
        <StatusBadge
          tone={
            capability.state === 'failed'
              ? 'error'
              : capability.available
                ? 'ready'
                : 'not_ready'
          }
          label={capability.state}
          className="px-2 py-0.5 text-[11px]"
        />
      </div>
      {capability.reason && (
        <p className="break-words text-slate-600 dark:text-slate-300">
          {capability.reason}
        </p>
      )}
    </li>
  )
}

export default function SystemStatusPanel({
  id,
  state,
  onClose,
}: SystemStatusPanelProps) {
  const {
    livenessStatus,
    health,
    livenessError,
    readinessStatus,
    readiness,
    readinessError,
    lastCheckedAt,
    refresh,
  } = state

  const isChecking =
    livenessStatus === 'checking' || readinessStatus === 'checking'
  const livenessBadge = getLivenessBadge(livenessStatus)
  const readinessBadge = getReadinessBadge(readinessStatus)
  const engineEntries = readiness ? Object.entries(readiness.data.engines) : []
  const checkEntries = readiness ? Object.entries(readiness.data.checks) : []

  return (
    <section
      id={id}
      aria-labelledby="system-diagnostics-heading"
      className="border-b border-slate-200 bg-slate-100/70 dark:border-slate-800 dark:bg-slate-950/60"
    >
      <div className="mx-auto w-full max-w-7xl px-4 py-4 sm:px-6 lg:px-8">
        <Card>
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div>
              <h2
                id="system-diagnostics-heading"
                className="text-base font-semibold text-slate-900 dark:text-slate-100"
              >
                System diagnostics
              </h2>
              <p className="mt-0.5 text-xs text-slate-600 dark:text-slate-300">
                {lastCheckedAt
                  ? `Last checked at ${formatTimestamp(lastCheckedAt)}`
                  : 'Checking backend liveness and readiness…'}
              </p>
            </div>

            <div className="flex items-center gap-2">
              <Button
                variant="secondary"
                size="sm"
                isLoading={isChecking}
                loadingLabel="Checking"
                onClick={() => {
                  void refresh()
                }}
              >
                Retry
              </Button>
              <Button
                variant="ghost"
                size="sm"
                onClick={onClose}
                aria-label="Close system diagnostics"
              >
                Close
              </Button>
            </div>
          </div>

          <div className="mt-4 grid gap-4 md:grid-cols-2">
            {/* Liveness panel */}
            <div className="rounded-lg border border-slate-200 p-4 dark:border-slate-800">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h3 className="text-sm font-semibold text-slate-900 dark:text-slate-100">
                  Backend liveness
                </h3>
                <StatusBadge
                  tone={livenessBadge.tone}
                  label={livenessBadge.label}
                />
              </div>

              {health && (
                <dl className="mt-3 grid grid-cols-2 gap-x-3 gap-y-2 text-xs">
                  <div>
                    <dt className="text-slate-600 dark:text-slate-400">
                      Service
                    </dt>
                    <dd className="break-words font-medium text-slate-900 dark:text-slate-100">
                      {health.service}
                    </dd>
                  </div>
                  <div>
                    <dt className="text-slate-600 dark:text-slate-400">
                      Version
                    </dt>
                    <dd className="font-mono font-medium text-slate-900 dark:text-slate-100">
                      {health.version}
                    </dd>
                  </div>
                  <div>
                    <dt className="text-slate-600 dark:text-slate-400">
                      Status
                    </dt>
                    <dd className="font-medium text-slate-900 dark:text-slate-100">
                      {health.status}
                    </dd>
                  </div>
                  <div>
                    <dt className="text-slate-600 dark:text-slate-400">
                      Endpoint
                    </dt>
                    <dd className="font-mono text-slate-900 dark:text-slate-100">
                      /api/v1/health
                    </dd>
                  </div>
                </dl>
              )}

              {livenessError && (
                <Alert
                  className="mt-3"
                  tone="error"
                  title={livenessError.title}
                  message={livenessError.message}
                  recoveryHint={livenessError.recoveryHint}
                  correlationId={livenessError.correlationId}
                />
              )}
            </div>

            {/* Readiness panel */}
            <div className="rounded-lg border border-slate-200 p-4 dark:border-slate-800">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h3 className="text-sm font-semibold text-slate-900 dark:text-slate-100">
                  Processing readiness
                </h3>
                <StatusBadge
                  tone={readinessBadge.tone}
                  label={readinessBadge.label}
                />
              </div>

              {readiness && (
                <div className="mt-3 space-y-3">
                  {readinessStatus === 'not_ready' && (
                    <p className="rounded-md border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-950 dark:border-amber-800 dark:bg-amber-950/60 dark:text-amber-100">
                      The backend is reachable, but reported{' '}
                      <span className="font-semibold">
                        {readiness.data.status}
                      </span>{' '}
                      (HTTP {readiness.httpStatus}). Actual processing
                      readiness is not yet met because one or more capabilities
                      are unavailable.
                    </p>
                  )}

                  <dl className="grid grid-cols-2 gap-x-3 gap-y-2 text-xs sm:grid-cols-3">
                    <div>
                      <dt className="text-slate-600 dark:text-slate-400">
                        Storage OK
                      </dt>
                      <dd className="font-medium text-slate-900 dark:text-slate-100">
                        {formatBoolean(readiness.data.storage_ok)}
                      </dd>
                    </div>
                    <div>
                      <dt className="text-slate-600 dark:text-slate-400">
                        OCR available
                      </dt>
                      <dd className="font-medium text-slate-900 dark:text-slate-100">
                        {formatBoolean(readiness.data.ocr_available)}
                      </dd>
                    </div>
                    <div>
                      <dt className="text-slate-600 dark:text-slate-400">
                        External AI
                      </dt>
                      <dd className="font-medium text-slate-900 dark:text-slate-100">
                        {formatBoolean(readiness.data.external_ai_enabled)}
                      </dd>
                    </div>
                  </dl>

                  {engineEntries.length > 0 && (
                    <div>
                      <p className="text-xs font-medium text-slate-700 dark:text-slate-300">
                        Engines
                      </p>
                      <ul className="mt-1.5 space-y-1.5">
                        {engineEntries.map(([name, capability]) => (
                          <CapabilityRow
                            key={name}
                            name={name}
                            capability={capability}
                          />
                        ))}
                      </ul>
                    </div>
                  )}

                  <div>
                    <p className="text-xs font-medium text-slate-700 dark:text-slate-300">
                      Devices
                    </p>
                    <ul className="mt-1.5 space-y-1.5">
                      <CapabilityRow
                        name="CPU"
                        capability={readiness.data.devices.cpu}
                      />
                      <CapabilityRow
                        name="CUDA"
                        capability={readiness.data.devices.cuda}
                      />
                    </ul>
                  </div>

                  {checkEntries.length > 0 && (
                    <div>
                      <p className="text-xs font-medium text-slate-700 dark:text-slate-300">
                        Checks
                      </p>
                      <dl className="mt-1.5 grid grid-cols-2 gap-x-3 gap-y-1 text-xs">
                        {checkEntries.map(([checkName, passed]) => (
                          <div
                            key={checkName}
                            className="flex items-center justify-between gap-2 rounded bg-slate-50 px-2 py-1 dark:bg-slate-800/60"
                          >
                            <dt className="truncate font-mono text-slate-700 dark:text-slate-300">
                              {checkName}
                            </dt>
                            <dd
                              className={
                                passed
                                  ? 'font-semibold text-emerald-700 dark:text-emerald-300'
                                  : 'font-semibold text-amber-800 dark:text-amber-300'
                              }
                            >
                              {passed ? 'pass' : 'fail'}
                            </dd>
                          </div>
                        ))}
                      </dl>
                    </div>
                  )}
                </div>
              )}

              {readinessError && (
                <Alert
                  className="mt-3"
                  tone="error"
                  title={readinessError.title}
                  message={readinessError.message}
                  recoveryHint={readinessError.recoveryHint}
                  correlationId={readinessError.correlationId}
                />
              )}
            </div>
          </div>
        </Card>
      </div>
    </section>
  )
}
