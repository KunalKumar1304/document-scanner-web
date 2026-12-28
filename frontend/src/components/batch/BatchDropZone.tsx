import {
  useRef,
  useState,
  type ChangeEvent,
  type DragEvent,
} from 'react'
import type { UploadQueueItem } from '../../contexts/MultiPageContext'
import { cn } from '../../utils/cn'
import { MAX_BATCH_UPLOAD_FILES } from '../../utils/batchValidation'
import {
  IMAGE_ACCEPT_ATTRIBUTE,
  MAX_UPLOAD_BYTES,
  formatFileSize,
} from '../../utils/validation'
import Alert from '../ui/Alert'
import Button from '../ui/Button'
import StatusBadge, { type StatusBadgeTone } from '../ui/StatusBadge'

export interface BatchDropZoneProps {
  queue: UploadQueueItem[]
  onFilesSelected: (files: File[]) => void
  onOpenCamera: () => void
  onRetryItem: (itemId: string) => void
  onDismissItem: (itemId: string) => void
  onClearUploaded: () => void
  chunkNotice?: string | null
  disabled?: boolean
  className?: string
}

function hasDraggedFiles(event: DragEvent<HTMLDivElement>): boolean {
  const types = event.dataTransfer?.types
  if (!types) {
    return false
  }
  return Array.from(types).includes('Files')
}

function getUploadStatusBadge(status: UploadQueueItem['status']): {
  tone: StatusBadgeTone
  label: string
} {
  switch (status) {
    case 'validating':
      return { tone: 'checking', label: 'Validating' }
    case 'uploading':
      return { tone: 'checking', label: 'Uploading' }
    case 'uploaded':
      return { tone: 'ready', label: 'Uploaded' }
    case 'rejected':
      return { tone: 'error', label: 'Rejected' }
  }
}

export default function BatchDropZone({
  queue,
  onFilesSelected,
  onOpenCamera,
  onRetryItem,
  onDismissItem,
  onClearUploaded,
  chunkNotice = null,
  disabled = false,
  className,
}: BatchDropZoneProps) {
  const inputRef = useRef<HTMLInputElement | null>(null)
  const dragDepthRef = useRef(0)
  const [isDragActive, setIsDragActive] = useState(false)

  const openFilePicker = () => {
    if (disabled) {
      return
    }
    inputRef.current?.click()
  }

  const handleInputChange = (event: ChangeEvent<HTMLInputElement>) => {
    const selected = event.target.files ? Array.from(event.target.files) : []
    event.target.value = ''
    if (selected.length > 0 && !disabled) {
      onFilesSelected(selected)
    }
  }

  const handleDragEnter = (event: DragEvent<HTMLDivElement>) => {
    event.preventDefault()
    if (disabled || !hasDraggedFiles(event)) {
      return
    }
    dragDepthRef.current += 1
    setIsDragActive(true)
  }

  const handleDragOver = (event: DragEvent<HTMLDivElement>) => {
    if (disabled || !hasDraggedFiles(event)) {
      return
    }
    event.preventDefault()
    event.dataTransfer.dropEffect = 'copy'
  }

  const handleDragLeave = (event: DragEvent<HTMLDivElement>) => {
    event.preventDefault()
    if (!hasDraggedFiles(event)) {
      return
    }
    dragDepthRef.current = Math.max(0, dragDepthRef.current - 1)
    if (dragDepthRef.current === 0) {
      setIsDragActive(false)
    }
  }

  const handleDrop = (event: DragEvent<HTMLDivElement>) => {
    event.preventDefault()
    dragDepthRef.current = 0
    setIsDragActive(false)
    if (disabled || !hasDraggedFiles(event)) {
      return
    }
    const dropped = event.dataTransfer.files
      ? Array.from(event.dataTransfer.files)
      : []
    if (dropped.length > 0) {
      onFilesSelected(dropped)
    }
  }

  const uploadedCount = queue.filter((item) => item.status === 'uploaded').length

  return (
    <div className={cn('space-y-4', className)}>
      <div
        onDragEnter={handleDragEnter}
        onDragOver={handleDragOver}
        onDragLeave={handleDragLeave}
        onDrop={handleDrop}
        data-drag-active={isDragActive || undefined}
        className={cn(
          'flex min-h-52 flex-col items-center justify-center rounded-xl border-2 border-dashed px-6 py-8 text-center transition-colors motion-reduce:transition-none',
          isDragActive
            ? 'border-blue-600 bg-blue-50/80 dark:border-blue-400 dark:bg-blue-950/40'
            : 'border-slate-300 bg-white dark:border-slate-700 dark:bg-slate-900',
          disabled && 'opacity-70',
        )}
      >
        <span
          aria-hidden="true"
          className={cn(
            'inline-flex h-12 w-12 items-center justify-center rounded-full',
            isDragActive
              ? 'bg-blue-100 text-blue-700 dark:bg-blue-900/70 dark:text-blue-200'
              : 'bg-slate-100 text-slate-600 dark:bg-slate-800 dark:text-slate-300',
          )}
        >
          <svg
            viewBox="0 0 24 24"
            fill="none"
            stroke="currentColor"
            strokeWidth={1.75}
            className="h-6 w-6"
            focusable="false"
          >
            <path
              strokeLinecap="round"
              strokeLinejoin="round"
              d="M12 16.5V9.75m0 0 3 3m-3-3-3 3M6.75 19.5a4.5 4.5 0 0 1-1.41-8.775 5.25 5.25 0 0 1 10.233-2.33 3 3 0 0 1 3.758 3.848A3.752 3.752 0 0 1 18 19.5H6.75Z"
            />
          </svg>
        </span>

        <h2 className="mt-4 text-lg font-semibold text-slate-900 dark:text-slate-100">
          {isDragActive
            ? 'Drop images to upload'
            : 'Add multiple document images'}
        </h2>

        <p className="mt-1.5 max-w-lg text-sm text-slate-600 dark:text-slate-300">
          Drag and drop multiple files, browse from your device, or capture a
          photo with your camera. Invalid files are rejected individually without
          blocking valid ones.
        </p>

        <input
          ref={inputRef}
          type="file"
          multiple
          accept={IMAGE_ACCEPT_ATTRIBUTE}
          onChange={handleInputChange}
          disabled={disabled}
          className="sr-only"
          aria-label="Choose multiple document image files"
          tabIndex={-1}
        />

        <div className="mt-5 flex flex-wrap items-center justify-center gap-3">
          <Button
            variant="primary"
            size="md"
            disabled={disabled}
            onClick={openFilePicker}
          >
            Select images
          </Button>
          <Button
            variant="secondary"
            size="md"
            disabled={disabled}
            onClick={onOpenCamera}
          >
            Capture with camera
          </Button>
        </div>

        <p className="mt-4 text-xs text-slate-600 dark:text-slate-400">
          JPEG (.jpg, .jpeg), PNG (.png), and WEBP (.webp) only · Max{' '}
          {formatFileSize(MAX_UPLOAD_BYTES)} per file · Uploaded in requests of
          up to {MAX_BATCH_UPLOAD_FILES} files. BMP and TIFF are not supported.
        </p>
      </div>

      {chunkNotice && (
        <Alert tone="info" title="Chunked upload" message={chunkNotice} />
      )}

      {queue.length > 0 && (
        <div className="rounded-xl border border-slate-200 bg-white dark:border-slate-800 dark:bg-slate-900">
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 px-4 py-3 dark:border-slate-800">
            <h3 className="text-sm font-semibold text-slate-900 dark:text-slate-100">
              Upload queue ({queue.length})
            </h3>
            {uploadedCount > 0 && (
              <Button variant="ghost" size="sm" onClick={onClearUploaded}>
                Clear uploaded
              </Button>
            )}
          </div>

          <ul
            className="divide-y divide-slate-200 dark:divide-slate-800"
            aria-label="File upload queue"
          >
            {queue.map((item) => {
              const badge = getUploadStatusBadge(item.status)
              return (
                <li
                  key={item.id}
                  className="flex flex-wrap items-start justify-between gap-3 px-4 py-3 text-sm"
                >
                  <div className="min-w-0 flex-1 space-y-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="truncate font-medium text-slate-900 dark:text-slate-100">
                        {item.fileName}
                      </span>
                      <span className="text-xs text-slate-500 dark:text-slate-400">
                        {formatFileSize(item.sizeBytes)}
                      </span>
                      <StatusBadge tone={badge.tone} label={badge.label} />
                    </div>
                    {item.warning && (
                      <p className="text-xs text-amber-800 dark:text-amber-300">
                        {item.warning}
                      </p>
                    )}
                    {item.error && (
                      <p
                        role="alert"
                        className="text-xs text-red-700 dark:text-red-300"
                      >
                        {item.error.message}{' '}
                        {item.error.recoveryHint && (
                          <span className="opacity-90">
                            {item.error.recoveryHint}
                          </span>
                        )}
                      </p>
                    )}
                  </div>

                  <div className="flex shrink-0 items-center gap-2">
                    {item.status === 'rejected' && item.retryable && (
                      <Button
                        variant="secondary"
                        size="sm"
                        disabled={disabled}
                        onClick={() => onRetryItem(item.id)}
                      >
                        Retry
                      </Button>
                    )}
                    {item.status === 'rejected' && (
                      <Button
                        variant="ghost"
                        size="sm"
                        onClick={() => onDismissItem(item.id)}
                        aria-label={`Dismiss ${item.fileName}`}
                      >
                        Dismiss
                      </Button>
                    )}
                  </div>
                </li>
              )
            })}
          </ul>
        </div>
      )}
    </div>
  )
}
