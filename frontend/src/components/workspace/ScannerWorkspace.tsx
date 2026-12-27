import { useEffect, useState } from 'react'
import { useSession } from '../../contexts/SessionContext'
import { useDocumentScanner } from '../../hooks/useDocumentScanner'
import { useDocumentUpload } from '../../hooks/useDocumentUpload'
import { buildVariantImageUrl } from '../../services/api'
import type { CornerPoint } from '../../types/api'
import { buildInsetCorners, normalizeRotationDeg } from '../../utils/geometry'
import DropZone from '../upload/DropZone'
import Alert from '../ui/Alert'
import Button from '../ui/Button'
import Card from '../ui/Card'
import Spinner from '../ui/Spinner'
import StatusBadge, { type StatusBadgeTone } from '../ui/StatusBadge'
import ComparisonView, { type CompareLayout } from './ComparisonView'
import CornerInspector from './CornerInspector'
import DetectionOverlay from './DetectionOverlay'
import ImageActionsBar from './ImageActionsBar'
import ImagePreview from './ImagePreview'
import MagnifierLoupe from './MagnifierLoupe'
import ScanControlsPanel from './ScanControlsPanel'
import ShortcutGuideModal from './ShortcutGuideModal'
import ZoomPanViewport, { MAX_ZOOM, MIN_ZOOM, ZOOM_STEP } from './ZoomPanViewport'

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

function isEditableTarget(target: EventTarget | null): boolean {
  if (!(target instanceof HTMLElement)) {
    return false
  }
  const tag = target.tagName
  return (
    tag === 'INPUT' ||
    tag === 'TEXTAREA' ||
    tag === 'SELECT' ||
    target.isContentEditable
  )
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

  const scanner = useDocumentScanner(activeImage)

  const [isAdjusting, setIsAdjusting] = useState(false)
  const [activeCornerIndex, setActiveCornerIndex] = useState(0)
  const [zoom, setZoom] = useState(1)
  const [panX, setPanX] = useState(0)
  const [panY, setPanY] = useState(0)
  const [loupeZoom, setLoupeZoom] = useState(3)
  const [dragLoupePoint, setDragLoupePoint] = useState<CornerPoint | null>(null)
  const [previewImgEl, setPreviewImgEl] = useState<HTMLImageElement | null>(null)
  const [compareLayout, setCompareLayout] = useState<CompareLayout>('single')
  const [shortcutGuideOpen, setShortcutGuideOpen] = useState(false)

  const isUploading = phase === 'uploading'
  const isReplacing = phase === 'replacing'
  const isRemoving = phase === 'removing'
  const isBusy = phase !== 'idle' || scanner.isBusy
  const sessionBadge = getSessionBadge(session.status)
  const expiryLabel = formatExpiry(session.expiresAt)

  const activeError = error ?? scanner.error
  const clearActiveError = () => {
    clearError()
    scanner.clearError()
  }

  const effectiveCorners: CornerPoint[] | null =
    activeImage
      ? (scanner.manualCorners ??
        scanner.detection?.corners ??
        buildInsetCorners(activeImage.width, activeImage.height, 0.05))
      : null

  const canCompare = Boolean(activeImage && scanner.scan)
  const beforeCompareUrl =
    activeImage && scanner.enhancement && scanner.scan
      ? `${buildVariantImageUrl(activeImage.sessionId, activeImage.imageId, 'warped_preview')}&rev=${scanner.previewRevision}`
      : (localPreviewUrl ?? activeImage?.previewUrl ?? '')
  const afterCompareUrl =
    activeImage && scanner.enhancement
      ? `${buildVariantImageUrl(activeImage.sessionId, activeImage.imageId, 'enhanced_preview')}&rev=${scanner.previewRevision}`
      : activeImage && scanner.scan
        ? `${buildVariantImageUrl(activeImage.sessionId, activeImage.imageId, 'warped_preview')}&rev=${scanner.previewRevision}`
        : ''
  const beforeCompareLabel = scanner.enhancement ? 'Warped' : 'Original'
  const afterCompareLabel = scanner.enhancement ? 'Enhanced' : 'Warped'

  const displayImage =
    activeImage && scanner.activePreviewUrl && scanner.scan
      ? {
          ...activeImage,
          previewUrl: scanner.activePreviewUrl,
          width: scanner.scan.width,
          height: scanner.scan.height,
        }
      : activeImage
  const previewVariantLabel =
    scanner.previewMode === 'enhanced'
      ? 'Enhanced scan'
      : scanner.previewMode === 'warped'
        ? 'Warped scan'
        : undefined
  const displayLocalPreviewUrl =
    scanner.activePreviewUrl !== null ? null : localPreviewUrl
  const showOverlay =
    Boolean(activeImage) &&
    scanner.previewMode === 'original' &&
    (scanner.detection !== null || isAdjusting)

  const handleToggleAdjust = () => {
    if (!activeImage) return
    if (!isAdjusting) {
      if (!scanner.manualCorners) {
        scanner.setManualCorners(
          scanner.detection?.corners ??
            buildInsetCorners(activeImage.width, activeImage.height, 0.05),
          false,
        )
      }
      scanner.setPreviewMode('original')
      setCompareLayout('single')
      setIsAdjusting(true)
    } else {
      setDragLoupePoint(null)
      setIsAdjusting(false)
    }
  }

  const handleFitViewport = () => {
    setZoom(1)
    setPanX(0)
    setPanY(0)
  }

  // Global keyboard shortcuts (SRS v1.3 F89) — paused inside editable inputs.
  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape' && shortcutGuideOpen) {
        setShortcutGuideOpen(false)
        return
      }
      if (isEditableTarget(event.target)) {
        return
      }
      if (event.key === '?') {
        event.preventDefault()
        setShortcutGuideOpen((prev) => !prev)
        return
      }
      if (!activeImage) {
        return
      }
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'z') {
        event.preventDefault()
        if (event.shiftKey) {
          scanner.redoCorners()
        } else {
          scanner.undoCorners()
        }
        return
      }
      if ((event.ctrlKey || event.metaKey) && event.key === 'Enter') {
        event.preventDefault()
        if (isAdjusting && effectiveCorners) {
          void scanner.commitCorners().then((ok) => {
            if (ok) {
              setIsAdjusting(false)
              setDragLoupePoint(null)
              void scanner.runScan()
            }
          })
        } else {
          void scanner.runScan()
        }
        return
      }
      if (event.key === '+' || event.key === '=') {
        event.preventDefault()
        setZoom((z) => Math.min(MAX_ZOOM, z + ZOOM_STEP))
      } else if (event.key === '-') {
        event.preventDefault()
        setZoom((z) => {
          const next = Math.max(MIN_ZOOM, z - ZOOM_STEP)
          if (next <= 1) {
            setPanX(0)
            setPanY(0)
          }
          return next
        })
      } else if (event.key === '0') {
        event.preventDefault()
        handleFitViewport()
      } else if (event.key.toLowerCase() === 'x' && !event.ctrlKey && !event.metaKey && !event.altKey) {
        event.preventDefault()
        scanner.resetCornersToAuto()
        scanner.scheduleLivePreview({
          corners: scanner.autoCorners ?? buildInsetCorners(activeImage.width, activeImage.height, 0.05),
        })
      } else if (event.key.toLowerCase() === 'r' && !event.ctrlKey && !event.metaKey) {
        event.preventDefault()
        const delta = event.shiftKey ? -90 : 90
        const nextRot = normalizeRotationDeg(scanner.rotationDeg + delta)
        scanner.setRotationDeg(nextRot)
        scanner.scheduleLivePreview({ rotationDeg: nextRot })
      }
    }

    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [activeImage, effectiveCorners, isAdjusting, scanner, shortcutGuideOpen])

  const handleStartNewSession = () => {
    scanner.reset()
    clearActiveError()
    setIsAdjusting(false)
    setCompareLayout('single')
    handleFitViewport()
    onStartNewSession()
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold tracking-tight text-slate-900 sm:text-3xl dark:text-slate-100">
            Document Workspace
          </h1>
          <p className="mt-1 text-sm text-slate-600 dark:text-slate-300">
            Upload, adjust corners, rotate, enhance, compare, and export your
            document image.
          </p>
        </div>
        <Button
          variant="secondary"
          size="sm"
          onClick={() => setShortcutGuideOpen(true)}
        >
          Shortcuts (?)
        </Button>
      </div>

      <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_340px]">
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

          {activeImage && displayImage && (
            <>
              {activeError && (
                <Alert
                  tone="error"
                  title={activeError.title}
                  message={activeError.message}
                  recoveryHint={activeError.recoveryHint}
                  correlationId={activeError.correlationId}
                  actionLabel={
                    activeError.actionType === 'new_session'
                      ? 'Start new session'
                      : undefined
                  }
                  onAction={
                    activeError.actionType === 'new_session'
                      ? handleStartNewSession
                      : undefined
                  }
                  onDismiss={clearActiveError}
                />
              )}

              {scanner.statusMessage && !activeError && (
                <div
                  role="status"
                  className="rounded-lg border border-blue-200 bg-blue-50 px-4 py-2.5 text-xs font-medium text-blue-900 dark:border-blue-900/60 dark:bg-blue-950/40 dark:text-blue-200"
                >
                  {scanner.statusMessage}
                </div>
              )}

              {scanner.detection && !scanner.detection.auto_detected && (
                <Alert
                  tone="warning"
                  title="Automatic boundary uncertain"
                  message="No strong document boundary was detected. A safe fallback boundary has been placed so you can adjust or scan the page."
                />
              )}

              {scanner.detection?.is_clipped && (
                <Alert
                  tone="warning"
                  title="Possible clipped document"
                  message="The provisional detector flagged potential edge clipping. Please inspect and adjust corners manually."
                />
              )}

              {validationWarning && (
                <Alert
                  tone="warning"
                  title="Metadata note"
                  message={validationWarning}
                />
              )}

              {/* Workspace mode toolbar: Adjust corners & Compare layout (F43, F45, F87) */}
              <div className="flex flex-wrap items-center justify-between gap-2">
                <Button
                  variant={isAdjusting ? 'primary' : 'secondary'}
                  size="sm"
                  onClick={handleToggleAdjust}
                  disabled={isBusy}
                >
                  {isAdjusting ? 'Done adjusting' : 'Adjust corners'}
                </Button>

                {canCompare && (
                  <div
                    role="group"
                    aria-label="Comparison view mode"
                    className="flex items-center gap-1"
                  >
                    {(
                      [
                        ['single', 'Single'],
                        ['side_by_side', 'Side-by-Side'],
                        ['split', 'Split'],
                      ] as const
                    ).map(([value, label]) => (
                      <button
                        key={value}
                        type="button"
                        aria-pressed={compareLayout === value}
                        onClick={() => {
                          setCompareLayout(value)
                          if (value !== 'single') {
                            setIsAdjusting(false)
                            setDragLoupePoint(null)
                          }
                        }}
                        className={`min-h-9 rounded-lg border px-2.5 text-xs font-medium transition-colors ${
                          compareLayout === value
                            ? 'border-blue-600 bg-blue-600 text-white'
                            : 'border-slate-300 bg-white text-slate-700 hover:bg-slate-50 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200 dark:hover:bg-slate-800'
                        }`}
                      >
                        {label}
                      </button>
                    ))}
                  </div>
                )}
              </div>

              {compareLayout !== 'single' && canCompare ? (
                <ComparisonView
                  layout={compareLayout}
                  beforeUrl={beforeCompareUrl}
                  afterUrl={afterCompareUrl}
                  beforeLabel={beforeCompareLabel}
                  afterLabel={afterCompareLabel}
                />
              ) : (
                <ZoomPanViewport
                  zoom={zoom}
                  panX={panX}
                  panY={panY}
                  onZoomChange={setZoom}
                  onPanChange={(x, y) => {
                    setPanX(x)
                    setPanY(y)
                  }}
                  onFit={handleFitViewport}
                  loupeZoom={loupeZoom}
                  onLoupeZoomChange={setLoupeZoom}
                  showLoupeControl={isAdjusting}
                >
                  <ImagePreview
                    image={displayImage}
                    localPreviewUrl={displayLocalPreviewUrl}
                    isReplacing={isReplacing}
                    onPreviewError={handlePreviewLoadError}
                    onImageElementReady={setPreviewImgEl}
                    variantLabel={previewVariantLabel}
                    overlaySlot={
                      showOverlay && effectiveCorners ? (
                        <>
                          <DetectionOverlay
                            detection={scanner.detection}
                            corners={isAdjusting ? effectiveCorners : undefined}
                            imageWidth={activeImage.width}
                            imageHeight={activeImage.height}
                            editable={isAdjusting}
                            activeCornerIndex={isAdjusting ? activeCornerIndex : null}
                            onSelectCorner={setActiveCornerIndex}
                            onCornersChange={(next, push) => {
                              scanner.setManualCorners(next, push)
                              scanner.scheduleLivePreview({ corners: next })
                            }}
                            onDragStateChange={(_idx, pt) => {
                              setDragLoupePoint(pt)
                            }}
                          />
                          {isAdjusting && (
                            <MagnifierLoupe
                              imageElement={previewImgEl}
                              point={dragLoupePoint}
                              imageWidth={activeImage.width}
                              imageHeight={activeImage.height}
                              zoom={loupeZoom}
                              visible={dragLoupePoint !== null}
                            />
                          )}
                        </>
                      ) : undefined
                    }
                  />
                </ZoomPanViewport>
              )}

              {/* Debounced live preview strip (F53) */}
              {(scanner.livePreviewUrl || scanner.isLivePreviewLoading) && (
                <div className="flex items-center gap-3 rounded-lg border border-slate-200 bg-white p-3 text-xs dark:border-slate-800 dark:bg-slate-900">
                  {scanner.isLivePreviewLoading && (
                    <Spinner size="sm" label="Updating live preview" />
                  )}
                  <div className="min-w-0 flex-1">
                    <p className="font-medium text-slate-800 dark:text-slate-100">
                      Live perspective preview (reduced resolution)
                    </p>
                    <p className="text-slate-500 dark:text-slate-400">
                      Click Scan / Rescan or Apply geometry to commit full resolution.
                    </p>
                  </div>
                  {scanner.livePreviewUrl && (
                    <img
                      src={scanner.livePreviewUrl}
                      alt="Live perspective preview"
                      className="h-16 w-auto rounded border border-slate-300 object-contain dark:border-slate-700"
                    />
                  )}
                </div>
              )}

              <ImageActionsBar
                onReplaceFile={(file) => {
                  void replace(file)
                }}
                onRemove={() => {
                  void remove()
                }}
                onDetect={() => {
                  void scanner.detect()
                }}
                onScan={() => {
                  setIsAdjusting(false)
                  setDragLoupePoint(null)
                  void scanner.runScan()
                }}
                onCancel={cancel}
                hasScan={scanner.scan !== null}
                isDetecting={scanner.phase === 'detecting'}
                isScanning={scanner.phase === 'scanning'}
                isReplacing={isReplacing}
                isRemoving={isRemoving}
                disabled={
                  scanner.isBusy &&
                  scanner.phase !== 'detecting' &&
                  scanner.phase !== 'scanning'
                }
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
          {activeImage && isAdjusting && effectiveCorners && (
            <CornerInspector
              corners={effectiveCorners}
              imageWidth={activeImage.width}
              imageHeight={activeImage.height}
              activeCornerIndex={activeCornerIndex}
              canUndo={scanner.canUndo}
              canRedo={scanner.canRedo}
              isBusy={isBusy}
              isUpdating={scanner.phase === 'updating_corners'}
              onSelectCorner={setActiveCornerIndex}
              onCornersChange={(next, push) => {
                scanner.setManualCorners(next, push)
                scanner.scheduleLivePreview({ corners: next })
              }}
              onUndo={scanner.undoCorners}
              onRedo={scanner.redoCorners}
              onResetAuto={scanner.resetCornersToAuto}
              onResetFullFrame={scanner.resetCornersToFullFrame}
              onResetInset={scanner.resetCornersToInset}
              onCommit={() => {
                void scanner.commitCorners().then((ok) => {
                  if (ok) {
                    void scanner.runScan()
                  }
                })
              }}
            />
          )}

          {activeImage && (
            <ScanControlsPanel
              key={activeImage.imageId}
              sessionId={activeImage.sessionId}
              phase={scanner.phase}
              isBusy={isBusy}
              detection={scanner.detection}
              scan={scanner.scan}
              enhancement={scanner.enhancement}
              lastExport={scanner.lastExport}
              previewMode={scanner.previewMode}
              onPreviewModeChange={scanner.setPreviewMode}
              onApplyEnhancement={(req) => {
                void scanner.applyEnhancement(req)
              }}
              onExport={(opts) => {
                void scanner.runExport(opts)
              }}
              rotationDeg={scanner.rotationDeg}
              autoAlign={scanner.autoAlign}
              aspectMode={scanner.aspectMode}
              onRotationChange={(deg) => {
                scanner.setRotationDeg(deg)
                scanner.scheduleLivePreview({ rotationDeg: deg })
              }}
              onAutoAlignChange={(enabled) => {
                scanner.setAutoAlign(enabled)
                scanner.scheduleLivePreview({ autoAlign: enabled })
              }}
              onAspectModeChange={(mode) => {
                scanner.setAspectMode(mode)
                scanner.scheduleLivePreview({ aspectMode: mode })
              }}
              onApplyGeometry={() => {
                void scanner.runScan()
              }}
            />
          )}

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

      <ShortcutGuideModal
        open={shortcutGuideOpen}
        onClose={() => setShortcutGuideOpen(false)}
      />
    </div>
  )
}

export default function ScannerWorkspace() {
  const session = useSession()
  const [workspaceGeneration, setWorkspaceGeneration] = useState(0)

  const handleStartNewSession = () => {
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
