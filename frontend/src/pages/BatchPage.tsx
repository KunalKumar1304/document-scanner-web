import { useState } from 'react'
import { Link } from 'react-router'
import BatchDropZone from '../components/batch/BatchDropZone'
import BatchQueuePanel from '../components/batch/BatchQueuePanel'
import CameraCaptureModal from '../components/batch/CameraCaptureModal'
import MultiPageExportPanel from '../components/batch/MultiPageExportPanel'
import PageOrganizer from '../components/batch/PageOrganizer'
import ProcessingDashboard from '../components/batch/ProcessingDashboard'
import Alert from '../components/ui/Alert'
import { useMultiPage } from '../contexts/MultiPageContext'
import { useSession } from '../contexts/SessionContext'

export default function BatchPage() {
  const {
    sessionId,
    status: sessionStatus,
    ensureSession,
  } = useSession()
  const {
    pages,
    batches,
    activeBatch,
    uploadQueue,
    selectedPageIds,
    lastRemovedPages,
    isSubmittingBatch,
    isSessionClosing,
    error,
    chunkNotice,
    pollingState,
    pollingIntervalMs,
    pollingBackoffSeconds,
    lastPollError,
    uploadFiles,
    registerUploadedImage,
    retryUploadItem,
    dismissUploadItem,
    clearCompletedUploads,
    submitBatch,
    cancelBatch,
    retryBatch,
    addUploadedImagesToPages,
    insertPages,
    reorderPages,
    removePages,
    undoRemovePages,
    replacePage,
    rotatePages,
    setActiveBatchId,
    setSelectedPageIds,
    clearError,
  } = useMultiPage()

  const [cameraOpen, setCameraOpen] = useState(false)

  const handleNavigateToItem = (imageId: string) => {
    if (typeof document === 'undefined') {
      return
    }
    const matchingLink = document.querySelector<HTMLElement>(
      `a[href*="imageId=${encodeURIComponent(imageId)}"]`,
    )
    matchingLink?.focus()
    if (typeof matchingLink?.scrollIntoView === 'function') {
      matchingLink.scrollIntoView({ behavior: 'smooth', block: 'center' })
    }
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold tracking-tight text-slate-900 dark:text-slate-100">
            Batch &amp; Multi-Page
          </h1>
          <p className="mt-1 text-sm text-slate-600 dark:text-slate-300">
            Upload multiple images, capture frames, scan batches, organize your
            page stack, and export multi-page PDF or ZIP bundles.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-3">
          {pages.length > 0 && (
            <span className="rounded-full border border-slate-300 bg-slate-100 px-3 py-1 text-xs font-medium text-slate-700 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-200">
              {pages.length} page(s) in stack
            </span>
          )}
          <Link
            to="/"
            className="inline-flex min-h-11 items-center rounded-lg border border-slate-300 bg-white px-3 text-sm font-medium text-slate-800 hover:bg-slate-50 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-blue-600 dark:border-slate-600 dark:bg-slate-800 dark:text-slate-100 dark:hover:bg-slate-700 dark:focus-visible:outline-blue-400"
          >
            Open Single Scan
          </Link>
        </div>
      </div>

      {sessionStatus === 'closing' && (
        <Alert
          tone="warning"
          title="Session closing"
          message="Your active session is closing. Uploads, batch actions, page edits, and exports are temporarily disabled."
        />
      )}

      {sessionStatus === 'expired' && (
        <Alert
          tone="warning"
          title="Session expired"
          message="Your previous session expired. Uploading images will automatically start a fresh session."
        />
      )}

      {error && (
        <Alert
          tone="error"
          title={error.title}
          message={error.message}
          recoveryHint={error.recoveryHint}
          correlationId={error.correlationId}
          onDismiss={clearError}
        />
      )}

      <ProcessingDashboard
        pages={pages}
        activeBatch={activeBatch}
        disabled={isSessionClosing}
        onCancelBatch={cancelBatch}
        onRetryBatch={retryBatch}
        onNavigateToItem={handleNavigateToItem}
      />

      <BatchDropZone
        queue={uploadQueue}
        chunkNotice={chunkNotice}
        disabled={isSessionClosing}
        onFilesSelected={(files) => void uploadFiles(files)}
        onOpenCamera={() => setCameraOpen(true)}
        onRetryItem={(itemId) => void retryUploadItem(itemId)}
        onDismissItem={dismissUploadItem}
        onClearUploaded={clearCompletedUploads}
      />

      <BatchQueuePanel
        sessionId={sessionId}
        uploadQueue={uploadQueue}
        pages={pages}
        batches={batches}
        activeBatch={activeBatch}
        isSubmittingBatch={isSubmittingBatch}
        isSessionClosing={isSessionClosing}
        pollingState={pollingState}
        pollingIntervalMs={pollingIntervalMs}
        pollingBackoffSeconds={pollingBackoffSeconds}
        lastPollError={lastPollError}
        onSubmitBatch={submitBatch}
        onCancelBatch={cancelBatch}
        onRetryBatch={retryBatch}
        onAddToPages={addUploadedImagesToPages}
        onSelectBatch={setActiveBatchId}
      />

      <PageOrganizer
        sessionId={sessionId}
        pages={pages}
        uploadQueue={uploadQueue}
        selectedPageIds={selectedPageIds}
        lastRemovedPages={lastRemovedPages}
        disabled={isSessionClosing}
        onSelectionChange={setSelectedPageIds}
        onReorder={reorderPages}
        onRotate={rotatePages}
        onInsertPages={insertPages}
        onReplacePage={replacePage}
        onRemovePages={removePages}
        onUndoRemove={undoRemovePages}
      />

      <MultiPageExportPanel
        sessionId={sessionId}
        pages={pages}
        selectedPageIds={selectedPageIds}
        activeBatch={activeBatch}
        disabled={isSessionClosing}
      />

      <CameraCaptureModal
        open={cameraOpen}
        disabled={isSessionClosing}
        ensureSession={ensureSession}
        onClose={() => setCameraOpen(false)}
        onCapturedUploaded={registerUploadedImage}
      />
    </div>
  )
}
