import { useMemo, useState, type DragEvent } from 'react'
import { Link } from 'react-router'
import type {
  RemovedPagesSnapshot,
  UploadQueueItem,
} from '../../contexts/MultiPageContext'
import { buildThumbnailUrl } from '../../services/api'
import type { PageResponse } from '../../types/api'
import { cn } from '../../utils/cn'
import Alert from '../ui/Alert'
import Button from '../ui/Button'
import Card from '../ui/Card'
import StatusBadge from '../ui/StatusBadge'

export const MAX_DOCUMENT_PAGES = 100

export type InsertPositionValidation =
  | { valid: true; insertIndex: number | null; error: null }
  | { valid: false; insertIndex: null; error: string }

/**
 * Strictly validates a 1-based insert position string against `1..pageCount+1`.
 * When `allowEmpty` is true (optional append UX), an exact empty string `""`
 * maps to `insertIndex: null`; whitespace-only or malformed strings reject.
 */
function validateInsertPosition(
  raw: string,
  pageCount: number,
  allowEmpty = true,
): InsertPositionValidation {
  const maxPos = pageCount + 1
  if (raw === '') {
    if (allowEmpty) {
      return { valid: true, insertIndex: null, error: null }
    }
    return {
      valid: false,
      insertIndex: null,
      error: `Enter a whole number between 1 and ${maxPos}.`,
    }
  }
  const trimmed = raw.trim()
  if (trimmed === '' || !/^\d+$/.test(trimmed)) {
    return {
      valid: false,
      insertIndex: null,
      error: `Enter a whole number between 1 and ${maxPos}.`,
    }
  }
  const parsed = Number(trimmed)
  if (!Number.isSafeInteger(parsed) || parsed < 1 || parsed > maxPos) {
    return {
      valid: false,
      insertIndex: null,
      error: `Position must be between 1 and ${maxPos} (1-based).`,
    }
  }
  return { valid: true, insertIndex: parsed - 1, error: null }
}

export interface PageOrganizerProps {
  sessionId: string | null
  pages: PageResponse[]
  uploadQueue: UploadQueueItem[]
  selectedPageIds: string[]
  lastRemovedPages: RemovedPagesSnapshot | null
  disabled?: boolean
  onSelectionChange: (pageIds: string[]) => void
  onReorder: (pageOrder: string[]) => Promise<boolean>
  onRotate: (pageIds: string[], deltaDeg: number) => Promise<boolean>
  onInsertPages: (
    imageIds: string[],
    insertIndex?: number | null,
  ) => Promise<boolean>
  onReplacePage: (
    pageId: string,
    imageId: string,
    preserveRotation: boolean,
  ) => Promise<boolean>
  onRemovePages: (pageIds: string[]) => Promise<boolean>
  onUndoRemove: () => Promise<boolean>
}

function getOrientationLabel(page: PageResponse): string {
  const baseW = page.warped_width ?? page.width
  const baseH = page.warped_height ?? page.height
  const swapped = page.rotation_deg === 90 || page.rotation_deg === 270
  const effW = swapped ? baseH : baseW
  const effH = swapped ? baseW : baseH
  if (effW > effH) return 'Landscape'
  if (effH > effW) return 'Portrait'
  return 'Square'
}

export default function PageOrganizer({
  sessionId,
  pages,
  uploadQueue,
  selectedPageIds,
  lastRemovedPages,
  disabled = false,
  onSelectionChange,
  onReorder,
  onRotate,
  onInsertPages,
  onReplacePage,
  onRemovePages,
  onUndoRemove,
}: PageOrganizerProps) {
  const [viewMode, setViewMode] = useState<'strip' | 'grid'>('strip')
  const [draggedPageId, setDraggedPageId] = useState<string | null>(null)
  const [insertImageId, setInsertImageId] = useState('')
  const [insertPosition, setInsertPosition] = useState('')
  const [replacingPageId, setReplacingPageId] = useState<string | null>(null)
  const [replaceImageId, setReplaceImageId] = useState('')
  const [preserveRotation, setPreserveRotation] = useState(false)
  const [confirmRemoveIds, setConfirmRemoveIds] = useState<string[] | null>(
    null,
  )

  const pageImageIds = useMemo(
    () => new Set(pages.map((p) => p.image_id)),
    [pages],
  )

  const availableImages = useMemo(() => {
    const seen = new Set<string>()
    return uploadQueue
      .filter((item) => item.status === 'uploaded' && item.image !== null)
      .filter((item) => {
        const iid = item.image!.image_id
        if (pageImageIds.has(iid) || seen.has(iid)) {
          return false
        }
        seen.add(iid)
        return true
      })
      .map((item) => ({
        imageId: item.image!.image_id,
        fileName: item.fileName,
      }))
  }, [pageImageIds, uploadQueue])

  const selectedSet = useMemo(() => new Set(selectedPageIds), [selectedPageIds])
  const selectedUnlockedIds = useMemo(
    () =>
      pages
        .filter(
          (p) => selectedSet.has(p.page_id) && p.active_batch_id === null,
        )
        .map((p) => p.page_id),
    [pages, selectedSet],
  )
  const atPageCap = pages.length >= MAX_DOCUMENT_PAGES

  const toggleSelect = (pageId: string) => {
    if (selectedSet.has(pageId)) {
      onSelectionChange(selectedPageIds.filter((id) => id !== pageId))
    } else {
      onSelectionChange([...selectedPageIds, pageId])
    }
  }

  const movePage = async (fromIdx: number, toIdx: number) => {
    if (
      disabled ||
      toIdx < 0 ||
      toIdx >= pages.length ||
      fromIdx === toIdx
    ) {
      return
    }
    const order = pages.map((p) => p.page_id)
    const [moved] = order.splice(fromIdx, 1)
    order.splice(toIdx, 0, moved)
    await onReorder(order)
  }

  const handleDragStart = (event: DragEvent<HTMLElement>, pageId: string) => {
    setDraggedPageId(pageId)
    event.dataTransfer.effectAllowed = 'move'
    event.dataTransfer.setData('text/plain', pageId)
  }

  const handleDropOn = async (
    event: DragEvent<HTMLElement>,
    targetPageId: string,
  ) => {
    event.preventDefault()
    const sourceId =
      draggedPageId || event.dataTransfer.getData('text/plain') || null
    setDraggedPageId(null)
    if (!sourceId || sourceId === targetPageId || disabled) {
      return
    }
    const fromIdx = pages.findIndex((p) => p.page_id === sourceId)
    const toIdx = pages.findIndex((p) => p.page_id === targetPageId)
    if (fromIdx < 0 || toIdx < 0) {
      return
    }
    await movePage(fromIdx, toIdx)
  }

  const insertPositionCheck = useMemo(
    () => validateInsertPosition(insertPosition, pages.length),
    [insertPosition, pages.length],
  )

  const handleInsertSubmit = async () => {
    if (disabled || atPageCap || !insertImageId || !insertPositionCheck.valid) {
      return
    }
    const ok = await onInsertPages(
      [insertImageId],
      insertPositionCheck.insertIndex,
    )
    if (ok) {
      setInsertImageId('')
      setInsertPosition('')
    }
  }

  const handleConfirmRemove = async () => {
    if (!confirmRemoveIds || confirmRemoveIds.length === 0) {
      return
    }
    await onRemovePages(confirmRemoveIds)
    setConfirmRemoveIds(null)
  }

  const handleReplaceSubmit = async () => {
    if (!replacingPageId || !replaceImageId) {
      return
    }
    const ok = await onReplacePage(
      replacingPageId,
      replaceImageId,
      preserveRotation,
    )
    if (ok) {
      setReplacingPageId(null)
      setReplaceImageId('')
      setPreserveRotation(false)
    }
  }

  return (
    <Card className="space-y-4">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="text-lg font-semibold text-slate-900 dark:text-slate-100">
            Page Organizer
          </h2>
          <p className="mt-0.5 text-sm text-slate-600 dark:text-slate-300">
            {pages.length} / {MAX_DOCUMENT_PAGES} pages · Drag cards or use Move
            Up / Move Down buttons to reorder.
          </p>
        </div>

        <div
          role="group"
          aria-label="Page organizer layout"
          className="flex items-center gap-1"
        >
          <Button
            variant={viewMode === 'strip' ? 'primary' : 'secondary'}
            size="sm"
            aria-pressed={viewMode === 'strip'}
            onClick={() => setViewMode('strip')}
          >
            Strip view
          </Button>
          <Button
            variant={viewMode === 'grid' ? 'primary' : 'secondary'}
            size="sm"
            aria-pressed={viewMode === 'grid'}
            onClick={() => setViewMode('grid')}
          >
            Grid view
          </Button>
        </div>
      </div>

      {atPageCap && (
        <Alert
          tone="warning"
          title="100-page limit reached"
          message="This document stack has reached the maximum of 100 pages. Remove a page before adding another."
        />
      )}

      {lastRemovedPages && (
        <Alert
          tone="info"
          title="Pages removed"
          message={`Removed ${lastRemovedPages.pages.length} page(s) from the stack.`}
          actionLabel="Undo remove"
          onAction={() => void onUndoRemove()}
        />
      )}

      {confirmRemoveIds && (
        <Alert
          tone="warning"
          title="Confirm page removal"
          message={`Remove ${confirmRemoveIds.length} page(s) from the document stack? Underlying uploaded images remain in the session so you can undo immediately.`}
          actionLabel="Confirm remove"
          onAction={() => void handleConfirmRemove()}
          onDismiss={() => setConfirmRemoveIds(null)}
        />
      )}

      {replacingPageId && (
        <div className="flex flex-wrap items-end gap-3 rounded-lg border border-blue-200 bg-blue-50/70 p-3 dark:border-blue-800 dark:bg-blue-950/40">
          <div className="min-w-48 flex-1 space-y-1">
            <label
              htmlFor="replace-page-select"
              className="block text-xs font-medium text-slate-800 dark:text-slate-100"
            >
              Replace page with uploaded image
            </label>
            <select
              id="replace-page-select"
              value={replaceImageId}
              onChange={(e) => setReplaceImageId(e.target.value)}
              disabled={disabled}
              className="min-h-11 w-full rounded-lg border border-slate-300 bg-white px-3 text-sm text-slate-900 dark:border-slate-600 dark:bg-slate-800 dark:text-slate-100"
            >
              <option value="">Choose an uploaded image…</option>
              {availableImages.map((img) => (
                <option key={img.imageId} value={img.imageId}>
                  {img.fileName}
                </option>
              ))}
            </select>
          </div>
          <label className="inline-flex min-h-11 cursor-pointer items-center gap-2 text-xs text-slate-800 dark:text-slate-200">
            <input
              type="checkbox"
              checked={preserveRotation}
              onChange={(e) => setPreserveRotation(e.target.checked)}
              className="h-4 w-4 rounded border-slate-300 text-blue-600"
            />
            Preserve rotation
          </label>
          <Button
            variant="primary"
            size="sm"
            disabled={disabled || !replaceImageId}
            onClick={() => void handleReplaceSubmit()}
          >
            Confirm replace
          </Button>
          <Button
            variant="ghost"
            size="sm"
            onClick={() => {
              setReplacingPageId(null)
              setReplaceImageId('')
            }}
          >
            Cancel
          </Button>
        </div>
      )}

      {/* Bulk selection + append/insert toolbar */}
      <div className="flex flex-wrap items-center justify-between gap-3 border-y border-slate-200 py-3 dark:border-slate-800">
        <div className="flex flex-wrap items-center gap-2">
          <Button
            variant="secondary"
            size="sm"
            disabled={disabled || pages.length === 0}
            onClick={() =>
              onSelectionChange(
                selectedPageIds.length === pages.length
                  ? []
                  : pages.map((p) => p.page_id),
              )
            }
          >
            {selectedPageIds.length === pages.length && pages.length > 0
              ? 'Clear selection'
              : 'Select all'}
          </Button>

          {selectedPageIds.length > 0 && (
            <>
              <span className="text-xs font-medium text-slate-600 dark:text-slate-300">
                {selectedPageIds.length} selected
              </span>
              <Button
                variant="secondary"
                size="sm"
                disabled={disabled || selectedUnlockedIds.length === 0}
                onClick={() => void onRotate(selectedUnlockedIds, -90)}
                aria-label="Rotate selected pages -90 degrees"
              >
                Rotate −90°
              </Button>
              <Button
                variant="secondary"
                size="sm"
                disabled={disabled || selectedUnlockedIds.length === 0}
                onClick={() => void onRotate(selectedUnlockedIds, 90)}
                aria-label="Rotate selected pages +90 degrees"
              >
                Rotate +90°
              </Button>
              <Button
                variant="secondary"
                size="sm"
                disabled={disabled || selectedUnlockedIds.length === 0}
                onClick={() => void onRotate(selectedUnlockedIds, 180)}
                aria-label="Rotate selected pages 180 degrees"
              >
                Rotate 180°
              </Button>
              <Button
                variant="danger"
                size="sm"
                disabled={disabled || selectedUnlockedIds.length === 0}
                onClick={() => setConfirmRemoveIds(selectedUnlockedIds)}
              >
                Remove selected
              </Button>
            </>
          )}
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <label htmlFor="insert-page-image" className="sr-only">
            Image to append or insert
          </label>
          <select
            id="insert-page-image"
            value={insertImageId}
            onChange={(e) => setInsertImageId(e.target.value)}
            disabled={disabled || atPageCap || availableImages.length === 0}
            className="min-h-11 max-w-52 rounded-lg border border-slate-300 bg-white px-2.5 text-xs text-slate-900 dark:border-slate-600 dark:bg-slate-800 dark:text-slate-100"
          >
            <option value="">
              {availableImages.length === 0
                ? 'No unadded uploads'
                : 'Select image to add…'}
            </option>
            {availableImages.map((img) => (
              <option key={img.imageId} value={img.imageId}>
                {img.fileName}
              </option>
            ))}
          </select>
          <label htmlFor="insert-page-pos" className="sr-only">
            Insert position (1-based, optional)
          </label>
          <input
            id="insert-page-pos"
            type="text"
            inputMode="numeric"
            value={insertPosition}
            onChange={(e) => setInsertPosition(e.target.value)}
            placeholder="Pos (end)"
            aria-invalid={!insertPositionCheck.valid}
            aria-describedby={
              !insertPositionCheck.valid ? 'insert-page-pos-error' : undefined
            }
            disabled={disabled || atPageCap || availableImages.length === 0}
            className={cn(
              'min-h-11 w-24 rounded-lg border bg-white px-2.5 text-xs text-slate-900 dark:bg-slate-800 dark:text-slate-100',
              !insertPositionCheck.valid
                ? 'border-red-500 dark:border-red-400'
                : 'border-slate-300 dark:border-slate-600',
            )}
          />
          <Button
            variant="secondary"
            size="sm"
            disabled={
              disabled ||
              atPageCap ||
              !insertImageId ||
              !insertPositionCheck.valid
            }
            onClick={() => void handleInsertSubmit()}
          >
            {insertPosition !== '' ? 'Insert page' : 'Append page'}
          </Button>
          {!insertPositionCheck.valid && (
            <p
              id="insert-page-pos-error"
              role="alert"
              className="w-full text-xs text-red-700 dark:text-red-300"
            >
              {insertPositionCheck.error}
            </p>
          )}
        </div>
      </div>

      {pages.length === 0 ? (
        <p className="py-6 text-center text-sm text-slate-600 dark:text-slate-300">
          No pages in the document stack yet. Run a batch scan with &ldquo;Add
          completed items to pages&rdquo; or append an uploaded image above.
        </p>
      ) : (
        <div
          aria-label="Document pages"
          className={cn(
            viewMode === 'strip'
              ? 'flex gap-3 overflow-x-auto pb-2'
              : 'grid grid-cols-1 gap-3 sm:grid-cols-2 md:grid-cols-3 xl:grid-cols-4',
          )}
        >
          {pages.map((page, idx) => {
            const isLocked = page.active_batch_id !== null
            const isSelected = selectedSet.has(page.page_id)
            const orientation = getOrientationLabel(page)
            const thumbUrl = sessionId
              ? buildThumbnailUrl(
                  sessionId,
                  page.image_id,
                  page.rotation_deg,
                  page.state_revision,
                )
              : page.thumbnail_url

            return (
              <article
                key={page.page_id}
                draggable={!disabled && !isLocked}
                onDragStart={(e) => handleDragStart(e, page.page_id)}
                onDragOver={(e) => {
                  if (!disabled && !isLocked) {
                    e.preventDefault()
                  }
                }}
                onDrop={(e) => void handleDropOn(e, page.page_id)}
                data-page-id={page.page_id}
                className={cn(
                  'flex flex-col rounded-lg border p-3 transition-colors',
                  viewMode === 'strip' && 'w-60 shrink-0',
                  isSelected
                    ? 'border-blue-500 bg-blue-50/40 dark:border-blue-400 dark:bg-blue-950/30'
                    : 'border-slate-200 bg-white dark:border-slate-700 dark:bg-slate-900',
                  isLocked && 'opacity-75',
                  draggedPageId === page.page_id && 'ring-2 ring-blue-500',
                )}
              >
                <div className="mb-2 flex items-center justify-between gap-2">
                  <label className="inline-flex cursor-pointer items-center gap-2 text-xs font-semibold text-slate-900 dark:text-slate-100">
                    <input
                      type="checkbox"
                      checked={isSelected}
                      onChange={() => toggleSelect(page.page_id)}
                      aria-label={`Select page ${idx + 1}`}
                      className="h-4 w-4 rounded border-slate-300 text-blue-600 focus-visible:outline-2 focus-visible:outline-blue-600"
                    />
                    Page {idx + 1}
                  </label>
                  <span className="rounded bg-slate-100 px-1.5 py-0.5 text-[11px] font-medium text-slate-700 dark:bg-slate-800 dark:text-slate-300">
                    {orientation}
                    {page.rotation_deg !== 0 ? ` · ${page.rotation_deg}°` : ''}
                  </span>
                </div>

                <div className="relative flex aspect-[4/3] items-center justify-center overflow-hidden rounded border border-slate-200 bg-slate-100 dark:border-slate-700 dark:bg-slate-800">
                  <img
                    src={thumbUrl}
                    alt={`Page ${idx + 1} thumbnail`}
                    loading="lazy"
                    className="h-full w-full object-contain"
                  />
                </div>

                <div className="mt-2 flex flex-wrap gap-1">
                  {page.needs_manual_review && (
                    <StatusBadge tone="not_ready" label="Needs review" />
                  )}
                  {page.is_clipped && (
                    <StatusBadge tone="not_ready" label="Clipped" />
                  )}
                  {isLocked && (
                    <StatusBadge
                      tone="checking"
                      label="Locked (409 while busy)"
                    />
                  )}
                </div>

                {isLocked && (
                  <p className="mt-1 text-[11px] text-amber-800 dark:text-amber-300">
                    Page is locked by an active batch operation (edits return
                    409).
                  </p>
                )}

                <div className="mt-3 flex flex-wrap gap-1">
                  <Button
                    variant="secondary"
                    size="sm"
                    disabled={disabled || isLocked || idx === 0}
                    onClick={() => void movePage(idx, idx - 1)}
                    aria-label={`Move page ${idx + 1} up`}
                  >
                    Up
                  </Button>
                  <Button
                    variant="secondary"
                    size="sm"
                    disabled={disabled || isLocked || idx === pages.length - 1}
                    onClick={() => void movePage(idx, idx + 1)}
                    aria-label={`Move page ${idx + 1} down`}
                  >
                    Down
                  </Button>
                  <Button
                    variant="secondary"
                    size="sm"
                    disabled={disabled || isLocked}
                    onClick={() => void onRotate([page.page_id], -90)}
                    aria-label={`Rotate page ${idx + 1} -90 degrees`}
                  >
                    −90°
                  </Button>
                  <Button
                    variant="secondary"
                    size="sm"
                    disabled={disabled || isLocked}
                    onClick={() => void onRotate([page.page_id], 90)}
                    aria-label={`Rotate page ${idx + 1} +90 degrees`}
                  >
                    +90°
                  </Button>
                  <Button
                    variant="secondary"
                    size="sm"
                    disabled={disabled || isLocked}
                    onClick={() => void onRotate([page.page_id], 180)}
                    aria-label={`Rotate page ${idx + 1} 180 degrees`}
                  >
                    180°
                  </Button>
                </div>

                <div className="mt-2 flex flex-wrap items-center gap-1.5">
                  <Link
                    to={`/?imageId=${encodeURIComponent(page.image_id)}&from=batch`}
                    className="inline-flex min-h-11 items-center rounded-lg border border-slate-300 bg-white px-2.5 text-xs font-medium text-slate-800 hover:bg-slate-50 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-blue-600 dark:border-slate-600 dark:bg-slate-800 dark:text-slate-100 dark:hover:bg-slate-700 dark:focus-visible:outline-blue-400"
                  >
                    Edit
                  </Link>
                  <Button
                    variant="secondary"
                    size="sm"
                    disabled={
                      disabled || isLocked || availableImages.length === 0
                    }
                    onClick={() => {
                      setReplacingPageId(page.page_id)
                      setReplaceImageId(availableImages[0]?.imageId ?? '')
                    }}
                    aria-label={`Replace page ${idx + 1}`}
                  >
                    Replace
                  </Button>
                  <Button
                    variant="ghost"
                    size="sm"
                    disabled={disabled || isLocked}
                    onClick={() => setConfirmRemoveIds([page.page_id])}
                    aria-label={`Remove page ${idx + 1}`}
                  >
                    Remove
                  </Button>
                </div>
              </article>
            )
          })}
        </div>
      )}
    </Card>
  )
}
