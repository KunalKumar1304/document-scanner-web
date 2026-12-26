import { useRef, type ChangeEvent } from 'react'
import { IMAGE_ACCEPT_ATTRIBUTE } from '../../utils/validation'
import Button from '../ui/Button'

export interface ImageActionsBarProps {
  onReplaceFile: (file: File) => void
  onRemove: () => void
  onCancel?: () => void
  onDetect?: () => void
  onScan?: () => void
  hasScan?: boolean
  isDetecting?: boolean
  isScanning?: boolean
  isReplacing?: boolean
  isRemoving?: boolean
  disabled?: boolean
}

export default function ImageActionsBar({
  onReplaceFile,
  onRemove,
  onCancel,
  onDetect,
  onScan,
  hasScan = false,
  isDetecting = false,
  isScanning = false,
  isReplacing = false,
  isRemoving = false,
  disabled = false,
}: ImageActionsBarProps) {
  const replaceInputRef = useRef<HTMLInputElement | null>(null)
  const isBusy =
    disabled || isReplacing || isRemoving || isDetecting || isScanning

  const openReplacePicker = () => {
    if (isBusy) {
      return
    }
    replaceInputRef.current?.click()
  }

  const handleFileChange = (event: ChangeEvent<HTMLInputElement>) => {
    const file = event.target.files?.[0]
    event.target.value = ''
    if (file && !isBusy) {
      onReplaceFile(file)
    }
  }

  return (
    <div className="flex flex-col gap-3 rounded-lg border border-slate-200 bg-white p-4 sm:flex-row sm:items-center sm:justify-between dark:border-slate-800 dark:bg-slate-900">
      <div className="flex flex-wrap items-center gap-2">
        <input
          ref={replaceInputRef}
          type="file"
          accept={IMAGE_ACCEPT_ATTRIBUTE}
          onChange={handleFileChange}
          disabled={isBusy}
          className="sr-only"
          aria-label="Choose replacement document image"
          tabIndex={-1}
        />

        <Button
          variant="secondary"
          size="md"
          isLoading={isReplacing}
          loadingLabel="Replacing…"
          disabled={isBusy && !isReplacing}
          onClick={openReplacePicker}
          className="w-full sm:w-auto"
        >
          Replace image
        </Button>

        {isReplacing && onCancel && (
          <Button
            variant="ghost"
            size="md"
            onClick={onCancel}
            className="w-full sm:w-auto"
          >
            Cancel
          </Button>
        )}

        <Button
          variant="danger"
          size="md"
          isLoading={isRemoving}
          loadingLabel="Removing…"
          disabled={isBusy && !isRemoving}
          onClick={onRemove}
          className="w-full sm:w-auto"
        >
          Remove image
        </Button>
      </div>

      <div className="flex flex-wrap items-center gap-2">
        {onDetect && (
          <Button
            variant="secondary"
            size="md"
            isLoading={isDetecting}
            loadingLabel="Detecting…"
            disabled={isBusy && !isDetecting}
            onClick={onDetect}
            className="w-full sm:w-auto"
          >
            Detect boundary
          </Button>
        )}

        {onScan && (
          <Button
            variant="primary"
            size="md"
            isLoading={isScanning}
            loadingLabel="Scanning…"
            disabled={isBusy && !isScanning}
            onClick={onScan}
            className="w-full sm:w-auto"
          >
            {hasScan ? 'Rescan document' : 'Scan document'}
          </Button>
        )}
      </div>
    </div>
  )
}
