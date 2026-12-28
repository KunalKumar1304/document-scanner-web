import { useCallback, useEffect, useRef, useState } from 'react'
import { ApiClientError } from '../services/api'
import {
  mapApiErrorToUserMessage,
  type UserErrorMessage,
} from '../utils/errorMessages'
import { validateImageFile } from '../utils/validation'

export type CameraStatus =
  | 'idle'
  | 'requesting'
  | 'active'
  | 'capturing'
  | 'error'

export interface CameraDeviceOption {
  deviceId: string
  label: string
}

export interface CameraCaptureState {
  status: CameraStatus
  stream: MediaStream | null
  devices: CameraDeviceOption[]
  activeDeviceId: string | null
  error: UserErrorMessage | null
  startCamera: (deviceId?: string) => Promise<boolean>
  stopCamera: () => void
  cancelCapture: () => void
  switchCamera: (deviceId?: string) => Promise<boolean>
  captureFromVideo: (video: HTMLVideoElement | null) => Promise<File | null>
  clearError: () => void
}

function stopMediaStreamTracks(stream: MediaStream | null): void {
  if (!stream) {
    return
  }
  const tracks = stream.getTracks()
  for (const track of tracks) {
    track.stop()
  }
}

function makeCameraError(code: string, cause?: unknown): UserErrorMessage {
  return mapApiErrorToUserMessage(
    new ApiClientError({
      message: code,
      code,
      status: null,
      cause,
    }),
  )
}

function mapMediaErrorCode(err: unknown): string {
  const name =
    typeof err === 'object' && err !== null && 'name' in err
      ? String((err as { name: unknown }).name)
      : ''
  if (name === 'NotAllowedError' || name === 'PermissionDeniedError') {
    return 'camera_permission_denied'
  }
  if (name === 'NotFoundError' || name === 'DevicesNotFoundError') {
    return 'camera_not_found'
  }
  if (
    name === 'NotReadableError' ||
    name === 'TrackStartError' ||
    name === 'AbortError'
  ) {
    return 'camera_in_use'
  }
  return 'camera_stream_error'
}

/**
 * Manages browser camera stream acquisition, device enumeration/switching,
 * canvas JPEG frame capture, validation via `validateImageFile()`, and
 * guaranteed MediaStreamTrack cleanup (`F04`).
 *
 * Never persists captured image data in `localStorage`.
 */
export function useCameraCapture(): CameraCaptureState {
  const [status, setStatus] = useState<CameraStatus>('idle')
  const [stream, setStream] = useState<MediaStream | null>(null)
  const [devices, setDevices] = useState<CameraDeviceOption[]>([])
  const [activeDeviceId, setActiveDeviceId] = useState<string | null>(null)
  const [error, setError] = useState<UserErrorMessage | null>(null)

  const streamRef = useRef<MediaStream | null>(null)
  const requestSeqRef = useRef(0)
  const captureSeqRef = useRef(0)
  const mountedRef = useRef(true)

  const releaseCurrentStream = useCallback(() => {
    const active = streamRef.current
    streamRef.current = null
    stopMediaStreamTracks(active)
    if (mountedRef.current) {
      setStream(null)
    }
  }, [])

  const stopCamera = useCallback(() => {
    requestSeqRef.current += 1
    captureSeqRef.current += 1
    releaseCurrentStream()
    if (mountedRef.current) {
      setStatus('idle')
    }
  }, [releaseCurrentStream])

  const cancelCapture = useCallback(() => {
    stopCamera()
  }, [stopCamera])

  useEffect(() => {
    mountedRef.current = true
    return () => {
      mountedRef.current = false
      requestSeqRef.current += 1
      captureSeqRef.current += 1
      stopMediaStreamTracks(streamRef.current)
      streamRef.current = null
    }
  }, [])

  const refreshDevices = useCallback(async (seq: number) => {
    if (typeof navigator === 'undefined') {
      return
    }
    const mediaDevices = navigator.mediaDevices
    if (!mediaDevices || typeof mediaDevices.enumerateDevices !== 'function') {
      return
    }
    try {
      const listed = await mediaDevices.enumerateDevices()
      if (!mountedRef.current || requestSeqRef.current !== seq) {
        return
      }
      const videoInputs = listed
        .filter((item) => item.kind === 'videoinput')
        .map((item, idx) => ({
          deviceId: item.deviceId,
          label: item.label.trim() || `Camera ${idx + 1}`,
        }))
      setDevices(videoInputs)
    } catch {
      // Device enumeration is best-effort UX; active stream still works.
    }
  }, [])

  const startCamera = useCallback(
    async (deviceId?: string): Promise<boolean> => {
      const seq = ++requestSeqRef.current
      captureSeqRef.current += 1
      releaseCurrentStream()
      setError(null)

      if (typeof window === 'undefined' || !window.isSecureContext) {
        setStatus('error')
        setError(makeCameraError('camera_insecure_origin'))
        return false
      }

      const mediaDevices =
        typeof navigator !== 'undefined' ? navigator.mediaDevices : undefined
      if (!mediaDevices || typeof mediaDevices.getUserMedia !== 'function') {
        setStatus('error')
        setError(makeCameraError('camera_unsupported'))
        return false
      }

      setStatus('requesting')
      const videoConstraint: MediaTrackConstraints = deviceId
        ? { deviceId: { exact: deviceId } }
        : { facingMode: { ideal: 'environment' } }

      try {
        const nextStream = await mediaDevices.getUserMedia({
          video: videoConstraint,
          audio: false,
        })

        // If closed, switched, or unmounted while awaiting permission, stop immediately.
        if (!mountedRef.current || requestSeqRef.current !== seq) {
          stopMediaStreamTracks(nextStream)
          return false
        }

        streamRef.current = nextStream
        setStream(nextStream)
        setStatus('active')

        const videoTrack = nextStream.getVideoTracks()[0]
        const settings =
          videoTrack && typeof videoTrack.getSettings === 'function'
            ? videoTrack.getSettings()
            : undefined
        setActiveDeviceId(settings?.deviceId ?? deviceId ?? null)

        await refreshDevices(seq)
        return true
      } catch (err: unknown) {
        releaseCurrentStream()
        if (!mountedRef.current || requestSeqRef.current !== seq) {
          return false
        }
        setStatus('error')
        setError(makeCameraError(mapMediaErrorCode(err), err))
        return false
      }
    },
    [refreshDevices, releaseCurrentStream],
  )

  const switchCamera = useCallback(
    async (deviceId?: string): Promise<boolean> => {
      if (deviceId) {
        return startCamera(deviceId)
      }
      if (devices.length < 2) {
        return startCamera(activeDeviceId ?? undefined)
      }
      const currentIdx = devices.findIndex((d) => d.deviceId === activeDeviceId)
      const nextDevice = devices[(currentIdx + 1) % devices.length]
      return startCamera(nextDevice.deviceId)
    },
    [activeDeviceId, devices, startCamera],
  )

  const captureFromVideo = useCallback(
    async (video: HTMLVideoElement | null): Promise<File | null> => {
      const captureSeq = ++captureSeqRef.current
      if (!video || !streamRef.current) {
        releaseCurrentStream()
        setStatus('error')
        setError(makeCameraError('camera_capture_failed'))
        return null
      }

      const width = video.videoWidth || 0
      const height = video.videoHeight || 0
      if (width <= 0 || height <= 0) {
        releaseCurrentStream()
        setStatus('error')
        setError(makeCameraError('camera_capture_failed'))
        return null
      }

      setStatus('capturing')
      setError(null)

      try {
        const canvas = document.createElement('canvas')
        canvas.width = width
        canvas.height = height
        const ctx = canvas.getContext('2d')
        if (!ctx) {
          throw new Error('Canvas 2D context unavailable')
        }
        ctx.drawImage(video, 0, 0, width, height)

        const blob = await new Promise<Blob | null>((resolve) => {
          canvas.toBlob((result) => resolve(result), 'image/jpeg', 0.92)
        })
        // Invalidate pending toBlob result if cancelled, stopped, switched, or unmounted.
        if (!mountedRef.current || captureSeqRef.current !== captureSeq) {
          return null
        }
        if (!blob) {
          releaseCurrentStream()
          setStatus('error')
          setError(makeCameraError('camera_capture_failed'))
          return null
        }

        const file = new File([blob], `camera_capture_${Date.now()}.jpg`, {
          type: 'image/jpeg',
        })
        const validation = validateImageFile(file)
        if (!mountedRef.current || captureSeqRef.current !== captureSeq) {
          return null
        }
        if (!validation.valid && validation.error) {
          releaseCurrentStream()
          setStatus('error')
          setError({
            title: 'Invalid Captured Image',
            message: validation.error.message,
            recoveryHint: validation.error.recoveryHint,
            retryable: false,
            actionType: 'choose_file',
            correlationId: null,
            code: validation.error.code,
          })
          return null
        }

        setStatus(streamRef.current ? 'active' : 'idle')
        return file
      } catch (err: unknown) {
        if (!mountedRef.current || captureSeqRef.current !== captureSeq) {
          return null
        }
        releaseCurrentStream()
        setStatus('error')
        setError(makeCameraError('camera_capture_failed', err))
        return null
      }
    },
    [releaseCurrentStream],
  )

  const clearError = useCallback(() => {
    setError(null)
  }, [])

  return {
    status,
    stream,
    devices,
    activeDeviceId,
    error,
    startCamera,
    stopCamera,
    cancelCapture,
    switchCamera,
    captureFromVideo,
    clearError,
  }
}
