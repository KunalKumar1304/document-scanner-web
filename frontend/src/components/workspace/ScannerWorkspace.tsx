import { useState } from 'react'
import { useSession } from '../../contexts/SessionContext'
import { useDocumentUpload } from '../../hooks/useDocumentUpload'
import DropZone from '../upload/DropZone'
import Alert from '../ui/Alert'
import Button from '../ui/Button'
import Card from '../ui/Card'
import Spinner from '../ui/Spinner'
import StatusBadge, { type StatusBadgeTone } from '../ui/StatusBadge'
import ImageActionsBar from './ImageActionsBar'
import ImagePreview from './ImagePreview'

function getSessionBadge(status: ReturnType<typeof useSession>['status']): {
  tone: StatusBadgeTone
  label: string
} {
  switch (status) {
    case 'active':
      return { tone: 'connected', label: 'Active' }
    case 'creating':
      return { tone: 'checking', label: 'Creating…' }
    case 'closing':
      return { tone: 'checking', label: 'Closing…' }
    case 'expired':
      return { tone: 'not_ready', label: 'Expired' }
    case 'error':
      return { tone: 'error', label: 'Error' }
    default:
      return { tone: 'neutral', label: 'Ready (lazy)' }
  }
}

function formatExpiry(iso: string | null): string | null {
  if (!iso) {
    return null
  }
  const date = new Date(iso)
  if (Number.isNaN(date.getTime())) {
    return iso
  }
  return date.toLocaleTimeString([], {
    hour: '2-digit',
    minute: '2-digit',
  })
}

interface ScannerWorkspaceContentProps {
  onStartNewSession: () => void
}

function ScannerWorkspaceContent({
  onStartNewSession,
}: ScannerWorkspaceContentProps) {
  const session = useSession()
  const {
    activeImage,
    localPreviewUrl,
    phase,
    error,
    validationWarning,
    upload,
    replace,
    remove,
    cancel,
    clearError,
    handlePreviewLoadError,
  } = useDocumentUpload()

  const isUploading = phase === 'uploading'
  const isReplacing = phase === 'replacing'
  const isRemoving = phase === 'removing'
  const isBusy = phase !== 'idle'
  const sessionBadge = getSessionBadge(session.status)
  const expiryLabel = formatExpiry(session.expiresAt)

  const handleStartNewSession = () => {
    clearError()
    onStartNewSession()
  }

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold tracking-tight text-slate-900 sm:text-3xl dark:text-slate-100">
          Document Workspace
        </h1>
        <p className="mt-1 text-sm text-slate-600 dark:text-slate-300">
          Upload, preview, replace, or remove a single document image in your
          active session.
        </p>
      </div>

      <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_320px]">
        <div className="min-w-0 space-y-4">
          {!activeImage && isUploading && (
            <Card className="flex min-h-56 flex-col items-center justify-center gap-4 text-center">
              <Spinner size="lg" label="Uploading document image" />
              <div className="space-y-1">
                <h2 className="text-base font-semibold text-slate-900 dark:text-slate-100">
                  Uploading document…
                </h2>
                <p className="max-w-md text-sm text-slate-600 dark:text-slate-300">
                  Sending your image to the configured backend for validation
                  and temporary session storage.
                </p>
              </div>
              <Button variant="secondary" size="md" onClick={cancel}>
                Cancel upload
              </Button>
              <p className="max-w-md text-xs text-slate-600 dark:text-slate-400">
                Cancelling stops waiting in the browser, but does not guarantee
                server-side rollback if the upload already committed. Any
                orphaned file is purged when the session expires.
              </p>
            </Card>
          )}

          {!activeImage && !isUploading && (
            <DropZone
              onFileSelected={(file) => {
                void upload(file)
              }}
              disabled={isBusy}
              error={error}
              onDismissError={clearError}
              validationWarning={validationWarning}
            />
          )}

          {activeImage && (
            <>
              {error && (
                <Alert
                  tone="error"
                  title={error.title}
                  message={error.message}
                  recoveryHint={error.recoveryHint}
                  correlationId={error.correlationId}
                  actionLabel={
                    error.actionType === 'new_session'
                      ? 'Start new session'
                      : undefined
                  }
                  onAction={
                    error.actionType === 'new_session'
                      ? handleStartNewSession
                      : undefined
                  }
                  onDismiss={clearError}
                />
              )}

              {validationWarning && (
                <Alert
                  tone="warning"
                  title="Metadata note"
                  message={validationWarning}
                />
              )}

              <ImagePreview
                image={activeImage}
                localPreviewUrl={localPreviewUrl}
                isReplacing={isReplacing}
                onPreviewError={handlePreviewLoadError}
              />

              <ImageActionsBar
                onReplaceFile={(file) => {
                  void replace(file)
                }}
                onRemove={() => {
                  void remove()
                }}
                onCancel={cancel}
                isReplacing={isReplacing}
                isRemoving={isRemoving}
              />
            </>
          )}

          {!activeImage && session.status === 'expired' && (
            <Alert
              tone="warning"
              title="Session expired"
              message="Your temporary session is no longer active on the backend."
              recoveryHint="Upload a new image or start a fresh session to continue."
              actionLabel="Start new session"
              onAction={handleStartNewSession}
            />
          )}
        </div>

        <aside
          aria-label="Session and workspace information"
          className="space-y-4"
        >
          <Card>
            <div className="flex items-center justify-between gap-2">
              <h2 className="text-sm font-semibold text-slate-900 dark:text-slate-100">
                Session
              </h2>
              <StatusBadge
                tone={sessionBadge.tone}
                label={sessionBadge.label}
              />
            </div>

            <dl className="mt-3 space-y-2 text-xs">
              <div>
                <dt className="text-slate-600 dark:text-slate-400">
                  Session ID
                </dt>
                <dd className="mt-0.5 truncate font-mono text-slate-900 dark:text-slate-100">
                  {session.sessionId ?? 'Created on first upload'}
                </dd>
              </div>
              {expiryLabel && (
                <div>
                  <dt className="text-slate-600 dark:text-slate-400">
                    Expires around
                  </dt>
                  <dd className="mt-0.5 text-slate-900 dark:text-slate-100">
                    {expiryLabel}
                  </dd>
                </div>
              )}
            </dl>

            {(session.status === 'active' ||
              session.status === 'expired' ||
              session.status === 'error') && (
              <div className="mt-4">
                <Button
                  variant="secondary"
                  size="sm"
                  onClick={handleStartNewSession}
                  disabled={isBusy}
                  className="w-full"
                >
                  Start new session
                </Button>
              </div>
            )}
          </Card>

          <Card>
            <h2 className="text-sm font-semibold text-slate-900 dark:text-slate-100">
              Upload notes
            </h2>
            <ul className="mt-2 space-y-2 text-xs leading-relaxed text-slate-600 dark:text-slate-300">
              <li>
                Supported formats are JPEG, PNG, and WEBP (max 25 MB). SRS v1.3
                F01 remains PARTIAL while BMP and TIFF are unsupported on the
                backend.
              </li>
              <li>
                Replacing uploads the new image first and keeps your previous
                image active if the replacement fails.
              </li>
              <li>
                Browser abort or timeout does not guarantee server-side rollback
                if an upload already committed; orphaned images are removed by
                session TTL cleanup (Plan R-15).
              </li>
            </ul>
          </Card>

          <Card>
            <h2 className="text-sm font-semibold text-slate-900 dark:text-slate-100">
              Privacy
            </h2>
            <p className="mt-2 text-xs leading-relaxed text-slate-600 dark:text-slate-300">
              Images are sent to the configured Document Scanner backend for
              processing. The Phase 5 frontend does not directly call external
              AI or third-party services. Any downstream processing depends on
              the backend deployment and configuration.
            </p>
          </Card>
        </aside>
      </div>
    </div>
  )
}

export default function ScannerWorkspace() {
  const session = useSession()
  const [workspaceGeneration, setWorkspaceGeneration] = useState(0)

  const handleStartNewSession = () => {
    // Delete/invalidate the previous session and remount workspace content so
    // useDocumentUpload aborts in-flight work, revokes any local blob URL, and
    // clears activeImage without modifying closed Stage 1 hooks.
    void session.resetSession()
    setWorkspaceGeneration((prev) => prev + 1)
  }

  return (
    <ScannerWorkspaceContent
      key={workspaceGeneration}
      onStartNewSession={handleStartNewSession}
    />
  )
}
