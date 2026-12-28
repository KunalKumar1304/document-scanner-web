import { useEffect, useMemo, useRef, useState } from 'react'
import { Link, useInRouterContext, useNavigate, useSearchParams } from 'react-router'
import { useOptionalMultiPage } from '../../contexts/MultiPageContext'
import { useSession } from '../../contexts/SessionContext'
import { useDocumentScanner } from '../../hooks/useDocumentScanner'
import { useDocumentUpload } from '../../hooks/useDocumentUpload'
import { buildImageUrl, buildVariantImageUrl } from '../../services/api'
import type { CornerPoint, UploadedDocumentImage } from '../../types/api'
import { buildInsetCorners, normalizeRotationDeg } from '../../utils/geometry'
import ClassificationPanel from '../classification/ClassificationPanel'
import QualityAssessmentPanel from '../quality/QualityAssessmentPanel'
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
  batchImageId?: string | null
  fromBatch?: boolean
  onNavigateBatchImage?: (imageId: string) => void
}

function ScannerWorkspaceContent({
  onStartNewSession,
  batchImageId = null,
  fromBatch = false,
  onNavigateBatchImage,
}: ScannerWorkspaceContentProps) {
  const session = useSession()
  const multiPage = useOptionalMultiPage()
  const {
    activeImage: uploadedActiveImage,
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

  const isBatchEditMode = Boolean(fromBatch && batchImageId)
  const batchPages = useMemo(
    () => multiPage?.pages ?? [],
    [multiPage?.pages],
  )
  const batchPageIndex = useMemo(() => {
    if (!isBatchEditMode || !batchImageId) return -1
    return batchPages.findIndex((p) => p.image_id === batchImageId)
  }, [batchImageId, batchPages, isBatchEditMode])
  const matchedBatchPage =
    batchPageIndex >= 0 ? batchPages[batchPageIndex] : null

  const matchedBatchItem = useMemo(() => {
    if (!isBatchEditMode || !batchImageId || !multiPage) return null
    for (const batch of multiPage.batches) {
      const hit = batch.items.find((item) => item.image_id === batchImageId)
      if (hit) return hit
    }
    return null
  }, [batchImageId, isBatchEditMode, multiPage])

  const fetchedBatchKeyRef = useRef<string | null>(null)
  const hydratedCornersKeyRef = useRef<string | null>(null)
  const refreshPagesFn = multiPage?.refreshPages
  const refreshBatchesFn = multiPage?.refreshBatches

  useEffect(() => {
    if (
      !isBatchEditMode ||
      !batchImageId ||
      !session.sessionId ||
      matchedBatchPage ||
      matchedBatchItem
    ) {
      return
    }
    const key = `${session.sessionId}:${batchImageId}`
    if (fetchedBatchKeyRef.current === key) {
      return
    }
    fetchedBatchKeyRef.current = key
    void refreshPagesFn?.()
    void refreshBatchesFn?.()
  }, [
    batchImageId,
    isBatchEditMode,
    matchedBatchItem,
    matchedBatchPage,
    refreshBatchesFn,
    refreshPagesFn,
    session.sessionId,
  ])

  const batchEditImage = useMemo<UploadedDocumentImage | null>(() => {
    if (!isBatchEditMode || !batchImageId || !session.sessionId) {
      return null
    }
    if (matchedBatchPage) {
      const rev = matchedBatchPage.state_revision
      return {
        imageId: matchedBatchPage.image_id,
        sessionId: session.sessionId,
        width: matchedBatchPage.width,
        height: matchedBatchPage.height,
        format: 'IMAGE',
        previewUrl: `${buildImageUrl(session.sessionId, matchedBatchPage.image_id)}?rev=${rev}`,
        fileName: `Page ${batchPageIndex + 1}`,
        sizeBytes: 0,
        uploadedAt: matchedBatchPage.created_at,
      }
    }
    if (matchedBatchItem) {
      return {
        imageId: matchedBatchItem.image_id,
        sessionId: session.sessionId,
        width: 1000,
        height: 1000,
        format: 'IMAGE',
        previewUrl: buildImageUrl(session.sessionId, matchedBatchItem.image_id),
        fileName: `Batch item ${matchedBatchItem.order_index + 1}`,
        sizeBytes: 0,
        uploadedAt: matchedBatchItem.started_at ?? '',
      }
    }
    return null
  }, [
    batchImageId,
    batchPageIndex,
    isBatchEditMode,
    matchedBatchItem,
    matchedBatchPage,
    session.sessionId,
  ])

  const activeImage = isBatchEditMode ? batchEditImage : uploadedActiveImage
  const isBatchItemLocked = Boolean(
    isBatchEditMode && matchedBatchPage?.active_batch_id,
  )
  const batchItemMissing =
    isBatchEditMode &&
    session.status === 'active' &&
    !multiPage?.isLoadingPages &&
    !matchedBatchPage &&
    !matchedBatchItem

  const scanner = useDocumentScanner(activeImage)

  // Hydrate saved corners when opening an individual page from Batch/Pages (F61).
  useEffect(() => {
    if (!isBatchEditMode || !matchedBatchPage) {
      return
    }
    const hydrateKey = `${matchedBatchPage.image_id}:${matchedBatchPage.state_revision}`
    if (hydratedCornersKeyRef.current === hydrateKey) {
      return
    }
    hydratedCornersKeyRef.current = hydrateKey
    const saved =
      matchedBatchPage.manual_corners ?? matchedBatchPage.auto_detected_corners
    if (saved && saved.length === 4) {
      scanner.setManualCorners(saved, false)
    }
  }, [isBatchEditMode, matchedBatchPage, scanner])

  const handleBatchRefreshAfterEdit = () => {
    if (isBatchEditMode) {
      void refreshPagesFn?.()
    }
  }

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
      const dialogOpen =
        shortcutGuideOpen ||
        (typeof document !== 'undefined' &&
          document.querySelector('[role="dialog"]') !== null)

      // F89 multi-page Previous/Next navigation (active only in batch edit mode with >1 page).
      if (
        isBatchEditMode &&
        !dialogOpen &&
        batchPages.length > 1 &&
        batchPageIndex >= 0 &&
        onNavigateBatchImage
      ) {
        const isPrevPage =
          (event.key === '[' && !event.ctrlKey && !event.metaKey) ||
          (event.altKey && event.key === 'ArrowLeft')
        const isNextPage =
          (event.key === ']' && !event.ctrlKey && !event.metaKey) ||
          (event.altKey && event.key === 'ArrowRight')
        if (isPrevPage) {
          event.preventDefault()
          if (batchPageIndex > 0) {
            onNavigateBatchImage(batchPages[batchPageIndex - 1].image_id)
          }
          return
        }
        if (isNextPage) {
          event.preventDefault()
          if (batchPageIndex < batchPages.length - 1) {
            onNavigateBatchImage(batchPages[batchPageIndex + 1].image_id)
          }
          return
        }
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
              void scanner.runScan().then((scanRes) => {
                if (scanRes && isBatchEditMode) void refreshPagesFn?.()
              })
            }
          })
        } else {
          void scanner.runScan().then((scanRes) => {
            if (scanRes && isBatchEditMode) void refreshPagesFn?.()
          })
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
  }, [
    activeImage,
    batchPageIndex,
    batchPages,
    effectiveCorners,
    isAdjusting,
    isBatchEditMode,
    onNavigateBatchImage,
    refreshPagesFn,
    scanner,
    shortcutGuideOpen,
  ])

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
      {isBatchEditMode && (
        <nav
          aria-label="Batch edit navigation"
          className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-blue-200 bg-blue-50/80 px-4 py-3 dark:border-blue-800 dark:bg-blue-950/40"
        >
          <div className="flex flex-wrap items-center gap-3">
            <Link
              to="/batch"
              className="inline-flex min-h-11 items-center rounded-lg border border-blue-300 bg-white px-3 text-sm font-medium text-blue-900 hover:bg-blue-50 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-blue-600 dark:border-blue-700 dark:bg-slate-900 dark:text-blue-200 dark:hover:bg-slate-800"
            >
              Back to Batch / Pages
            </Link>
            {batchPageIndex >= 0 && (
              <span className="text-sm font-semibold text-blue-950 dark:text-blue-100">
                Page {batchPageIndex + 1} of {batchPages.length}
              </span>
            )}
          </div>

          {batchPages.length > 1 && batchPageIndex >= 0 && onNavigateBatchImage && (
            <div className="flex items-center gap-2">
              <Button
                variant="secondary"
                size="sm"
                disabled={batchPageIndex === 0}
                onClick={() =>
                  onNavigateBatchImage(batchPages[batchPageIndex - 1].image_id)
                }
              >
                Previous page
              </Button>
              <Button
                variant="secondary"
                size="sm"
                disabled={batchPageIndex >= batchPages.length - 1}
                onClick={() =>
                  onNavigateBatchImage(batchPages[batchPageIndex + 1].image_id)
                }
              >
                Next page
              </Button>
            </div>
          )}
        </nav>
      )}

      {isBatchItemLocked && (
        <Alert
          tone="warning"
          title="Image locked by active batch (409)"
          message="This page is currently being processed by a batch job. Edits will return HTTP 409 image_processing until the batch finishes or is cancelled."
        />
      )}

      {batchItemMissing && (
        <Alert
          tone="error"
          title="Page image not found"
          message="The requested image could not be found in this session (it may have been removed or cleared)."
          recoveryHint="Return to Batch / Pages to select another item."
        />
      )}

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

          {!activeImage && !isUploading && !isBatchEditMode && (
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
                  void scanner.runScan().then((res) => {
                    if (res) handleBatchRefreshAfterEdit()
                  })
                }}
                onCancel={cancel}
                hasScan={scanner.scan !== null}
                isDetecting={scanner.phase === 'detecting'}
                isScanning={scanner.phase === 'scanning'}
                isReplacing={isReplacing}
                isRemoving={isRemoving}
                disabled={
                  isBatchItemLocked ||
                  (scanner.isBusy &&
                    scanner.phase !== 'detecting' &&
                    scanner.phase !== 'scanning')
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
                    void scanner.runScan().then((res) => {
                      if (res) handleBatchRefreshAfterEdit()
                    })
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
                void scanner.applyEnhancement(req).then((res) => {
                  if (res) handleBatchRefreshAfterEdit()
                })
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
                void scanner.runScan().then((res) => {
                  if (res) handleBatchRefreshAfterEdit()
                })
              }}
            />
          )}

          {activeImage && (
            <QualityAssessmentPanel
              key={`quality-${activeImage.sessionId}-${activeImage.imageId}`}
              sessionId={activeImage.sessionId}
              imageId={activeImage.imageId}
              hasScan={scanner.scan !== null}
              disabled={isBusy}
            />
          )}

          {activeImage && (
            <ClassificationPanel
              key={`classify-${activeImage.sessionId}-${activeImage.imageId}`}
              sessionId={activeImage.sessionId}
              imageId={activeImage.imageId}
              disabled={isBusy}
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

function ScannerWorkspaceRouterAdapter({
  onStartNewSession,
  workspaceGeneration,
}: {
  onStartNewSession: () => void
  workspaceGeneration: number
}) {
  const [searchParams] = useSearchParams()
  const navigate = useNavigate()
  const batchImageId = searchParams.get('imageId')
  const fromBatch = searchParams.get('from') === 'batch'

  return (
    <ScannerWorkspaceContent
      key={`${workspaceGeneration}:${fromBatch ? (batchImageId ?? '') : 'single'}`}
      onStartNewSession={onStartNewSession}
      batchImageId={batchImageId}
      fromBatch={fromBatch}
      onNavigateBatchImage={(nextId) => {
        void navigate(`/?imageId=${encodeURIComponent(nextId)}&from=batch`)
      }}
    />
  )
}

export default function ScannerWorkspace() {
  const session = useSession()
  const inRouter = useInRouterContext()
  const [workspaceGeneration, setWorkspaceGeneration] = useState(0)

  const handleStartNewSession = () => {
    void session.resetSession()
    setWorkspaceGeneration((prev) => prev + 1)
  }

  if (inRouter) {
    return (
      <ScannerWorkspaceRouterAdapter
        onStartNewSession={handleStartNewSession}
        workspaceGeneration={workspaceGeneration}
      />
    )
  }

  return (
    <ScannerWorkspaceContent
      key={workspaceGeneration}
      onStartNewSession={handleStartNewSession}
    />
  )
}
