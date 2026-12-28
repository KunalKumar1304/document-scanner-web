import { useCallback, useEffect, useId, useRef, useState } from 'react'
import { useCameraCapture } from '../../hooks/useCameraCapture'
import { uploadImage } from '../../services/api'
import type { ImageUploadResponse } from '../../types/api'
import {
  mapApiErrorToUserMessage,
  shouldSuppressError,
  type UserErrorMessage,
} from '../../utils/errorMessages'
import Alert from '../ui/Alert'
import Button from '../ui/Button'
import Spinner from '../ui/Spinner'

export interface CameraCaptureModalProps {
  open: boolean
  ensureSession: () => Promise<string>
  onClose: () => void
  onCapturedUploaded: (file: File, image: ImageUploadResponse) => void
  disabled?: boolean
}

export default function CameraCaptureModal({
  open,
  ensureSession,
  onClose,
  onCapturedUploaded,
  disabled = false,
}: CameraCaptureModalProps) {
  const titleId = useId()
  const videoRef = useRef<HTMLVideoElement | null>(null)
  const uploadAbortRef = useRef<AbortController | null>(null)
  const openRef = useRef(open)
  const mountedRef = useRef(true)
  const captureOpSeqRef = useRef(0)
  const [isUploading, setIsUploading] = useState(false)
  const [uploadError, setUploadError] = useState<UserErrorMessage | null>(null)
  const [prevOpen, setPrevOpen] = useState(open)

  // Reset upload UI state when the parent externally closes the modal (L-S4-COR-01).
  // Uses React's render-time prop-adjustment pattern to avoid cascading effect renders.
  if (prevOpen !== open) {
    setPrevOpen(open)
    if (!open) {
      setIsUploading(false)
      setUploadError(null)
    }
  }

  const {
    status,
    stream,
    devices,
    activeDeviceId,
    error: cameraError,
    startCamera,
    stopCamera,
    cancelCapture,
    switchCamera,
    captureFromVideo,
    clearError,
  } = useCameraCapture()

  const invalidateCaptureAndUpload = useCallback(() => {
    captureOpSeqRef.current += 1
    uploadAbortRef.current?.abort()
    uploadAbortRef.current = null
    cancelCapture()
  }, [cancelCapture])

  useEffect(() => {
    mountedRef.current = true
    return () => {
      mountedRef.current = false
      openRef.current = false
      invalidateCaptureAndUpload()
    }
  }, [invalidateCaptureAndUpload])

  // Start stream when opened; invalidate pending capture/upload and stop tracks on close/unmount.
  useEffect(() => {
    openRef.current = open
    if (!open) {
      invalidateCaptureAndUpload()
      return
    }
    void startCamera()
    return () => {
      openRef.current = false
      invalidateCaptureAndUpload()
    }
  }, [open, startCamera, invalidateCaptureAndUpload])

  // Attach active MediaStream to the live <video> element safely.
  useEffect(() => {
    const video = videoRef.current
    if (!video) {
      return
    }
    if ('srcObject' in video) {
      video.srcObject = stream
    }
  }, [stream])

  // Allow Escape to close modal, cancel pending capture/upload, and release tracks immediately.
  useEffect(() => {
    if (!open) {
      return
    }
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        event.preventDefault()
        openRef.current = false
        invalidateCaptureAndUpload()
        setIsUploading(false)
        setUploadError(null)
        clearError()
        onClose()
      }
    }
    document.addEventListener('keydown', handleKeyDown)
    return () => {
      document.removeEventListener('keydown', handleKeyDown)
    }
  }, [open, onClose, invalidateCaptureAndUpload, clearError])

  if (!open) {
    return null
  }

  const handleClose = () => {
    openRef.current = false
    invalidateCaptureAndUpload()
    setIsUploading(false)
    setUploadError(null)
    clearError()
    onClose()
  }

  const handleCaptureAndUpload = async () => {
    if (disabled || isUploading || !openRef.current) {
      return
    }
    const opSeq = ++captureOpSeqRef.current
    const isOpActive = (): boolean =>
      mountedRef.current &&
      openRef.current &&
      captureOpSeqRef.current === opSeq

    setUploadError(null)
    const file = await captureFromVideo(videoRef.current)
    // Abort upload completely if modal closed, cancelled, unmounted, or reopened while toBlob() was pending (M2).
    if (!file || !isOpActive()) {
      return
    }

    const controller = new AbortController()
    uploadAbortRef.current = controller
    setIsUploading(true)
    try {
      const sessionId = await ensureSession()
      if (!isOpActive() || controller.signal.aborted) {
        return
      }
      const response = await uploadImage(sessionId, file, controller.signal)
      if (!isOpActive() || controller.signal.aborted) {
        return
      }
      stopCamera()
      onCapturedUploaded(file, response)
      onClose()
    } catch (err: unknown) {
      if (!isOpActive() || shouldSuppressError(err) || controller.signal.aborted) {
        return
      }
      setUploadError(mapApiErrorToUserMessage(err))
    } finally {
      if (uploadAbortRef.current === controller) {
        uploadAbortRef.current = null
      }
      if (mountedRef.current && captureOpSeqRef.current === opSeq) {
        setIsUploading(false)
      }
    }
  }

  const activeError = uploadError ?? cameraError

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/70 p-4 backdrop-blur-xs"
      role="dialog"
      aria-modal="true"
      aria-labelledby={titleId}
    >
      <div className="w-full max-w-2xl rounded-xl border border-slate-200 bg-white shadow-xl dark:border-slate-700 dark:bg-slate-900">
        <div className="flex items-center justify-between border-b border-slate-200 px-5 py-4 dark:border-slate-800">
          <h2
            id={titleId}
            className="text-lg font-semibold text-slate-900 dark:text-slate-100"
          >
            Camera capture
          </h2>
          <Button
            variant="ghost"
            size="sm"
            onClick={handleClose}
            aria-label="Close camera capture"
          >
            Close
          </Button>
        </div>

        <div className="space-y-4 p-5">
          {devices.length > 1 && (
            <div className="flex flex-wrap items-center gap-3">
              <label
                htmlFor="camera-device-select"
                className="text-sm font-medium text-slate-700 dark:text-slate-200"
              >
                Camera
              </label>
              <select
                id="camera-device-select"
                value={activeDeviceId ?? ''}
                onChange={(e) => {
                  if (e.target.value) {
                    void switchCamera(e.target.value)
                  }
                }}
                disabled={isUploading || status === 'requesting'}
                className="min-h-11 rounded-lg border border-slate-300 bg-white px-3 text-sm text-slate-900 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-blue-600 dark:border-slate-600 dark:bg-slate-800 dark:text-slate-100 dark:focus-visible:outline-blue-400"
              >
                {devices.map((device) => (
                  <option key={device.deviceId} value={device.deviceId}>
                    {device.label}
                  </option>
                ))}
              </select>
              <Button
                variant="secondary"
                size="sm"
                onClick={() => void switchCamera()}
                disabled={isUploading || status === 'requesting'}
              >
                Switch camera
              </Button>
            </div>
          )}

          <div className="relative flex aspect-video items-center justify-center overflow-hidden rounded-lg bg-slate-950">
            <video
              ref={videoRef}
              autoPlay
              playsInline
              muted
              aria-label="Live camera preview"
              className="h-full w-full object-contain"
            />
            {status === 'requesting' && (
              <div className="absolute inset-0 flex flex-col items-center justify-center gap-2 bg-slate-950/75 text-white">
                <Spinner size="md" label="Requesting camera access" />
                <p className="text-sm">Requesting camera access…</p>
              </div>
            )}
          </div>

          {activeError && (
            <Alert
              tone="error"
              title={activeError.title}
              message={activeError.message}
              recoveryHint={activeError.recoveryHint}
              actionLabel="Use file upload instead"
              onAction={handleClose}
            />
          )}

          <p className="text-xs text-slate-600 dark:text-slate-400">
            Captured frames are converted to JPEG in memory, validated, and
            uploaded directly to your active session. Nothing is saved to
            browser localStorage.
          </p>
        </div>

        <div className="flex flex-wrap items-center justify-end gap-3 border-t border-slate-200 px-5 py-4 dark:border-slate-800">
          <Button variant="secondary" onClick={handleClose}>
            Cancel
          </Button>
          <Button
            variant="primary"
            onClick={() => void handleCaptureAndUpload()}
            disabled={disabled || status !== 'active' || isUploading}
            isLoading={isUploading || status === 'capturing'}
            loadingLabel={isUploading ? 'Uploading…' : 'Capturing…'}
          >
            Capture photo
          </Button>
        </div>
      </div>
    </div>
  )
}
