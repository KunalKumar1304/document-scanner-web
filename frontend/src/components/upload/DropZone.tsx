import {
  useRef,
  useState,
  type ChangeEvent,
  type DragEvent,
} from 'react'
import { cn } from '../../utils/cn'
import type { UserErrorMessage } from '../../utils/errorMessages'
import {
  IMAGE_ACCEPT_ATTRIBUTE,
  MAX_UPLOAD_BYTES,
  formatFileSize,
} from '../../utils/validation'
import Alert from '../ui/Alert'
import Button from '../ui/Button'

export interface DropZoneProps {
  onFileSelected: (file: File) => void
  disabled?: boolean
  error?: UserErrorMessage | null
  onDismissError?: () => void
  validationWarning?: string | null
  className?: string
}

function hasDraggedFiles(event: DragEvent<HTMLDivElement>): boolean {
  const types = event.dataTransfer?.types
  if (!types) {
    return false
  }
  return Array.from(types).includes('Files')
}

export default function DropZone({
  onFileSelected,
  disabled = false,
  error = null,
  onDismissError,
  validationWarning = null,
  className,
}: DropZoneProps) {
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
    const file = event.target.files?.[0]
    // Reset value so selecting the exact same file again triggers onChange.
    event.target.value = ''
    if (file && !disabled) {
      onFileSelected(file)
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

    const file = event.dataTransfer.files?.[0]
    if (file) {
      onFileSelected(file)
    }
  }

  return (
    <div className={cn('space-y-4', className)}>
      <div
        onDragEnter={handleDragEnter}
        onDragOver={handleDragOver}
        onDragLeave={handleDragLeave}
        onDrop={handleDrop}
        data-drag-active={isDragActive || undefined}
        className={cn(
          'flex min-h-56 flex-col items-center justify-center rounded-xl border-2 border-dashed px-6 py-10 text-center transition-colors motion-reduce:transition-none',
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
            ? 'Drop image to upload'
            : 'Upload a document image'}
        </h2>

        <p className="mt-1.5 max-w-md text-sm text-slate-600 dark:text-slate-300">
          {isDragActive
            ? 'Release your file to validate and upload it to your active session.'
            : 'Drag and drop a single image here, or browse from your device.'}
        </p>

        <input
          ref={inputRef}
          type="file"
          accept={IMAGE_ACCEPT_ATTRIBUTE}
          onChange={handleInputChange}
          disabled={disabled}
          className="sr-only"
          aria-label="Choose document image file"
          tabIndex={-1}
        />

        <div className="mt-5">
          <Button
            variant="primary"
            size="md"
            disabled={disabled}
            onClick={openFilePicker}
          >
            Select image
          </Button>
        </div>

        <div className="mt-5 space-y-1 text-xs text-slate-600 dark:text-slate-400">
          <p>
            Accepted formats: <span className="font-medium">JPEG</span>{' '}
            (.jpg, .jpeg), <span className="font-medium">PNG</span> (.png), and{' '}
            <span className="font-medium">WEBP</span> (.webp) · Max{' '}
            {formatFileSize(MAX_UPLOAD_BYTES)}
          </p>
          <p>
            Format support note (SRS v1.3 F01: PARTIAL): BMP and TIFF are not
            currently supported by the backend.
          </p>
        </div>
      </div>

      {validationWarning && (
        <Alert
          tone="warning"
          title="Metadata note"
          message={validationWarning}
        />
      )}

      {error && (
        <Alert
          tone="error"
          title={error.title}
          message={error.message}
          recoveryHint={error.recoveryHint}
          correlationId={error.correlationId}
          onDismiss={onDismissError}
        />
      )}
    </div>
  )
}
