import { useCallback, useEffect, useRef, useState } from 'react'
import { useNotifications } from '../contexts/NotificationContext'
import { useSession } from '../contexts/SessionContext'
import { ApiClientError, deleteImage, uploadImage } from '../services/api'
import type { UploadedDocumentImage } from '../types/api'
import {
  mapApiErrorToUserMessage,
  shouldSuppressError,
  type UserErrorMessage,
} from '../utils/errorMessages'
import { validateImageFile } from '../utils/validation'

export type UploadPhase = 'idle' | 'uploading' | 'replacing' | 'removing'

export interface DocumentUploadState {
  activeImage: UploadedDocumentImage | null
  localPreviewUrl: string | null
  phase: UploadPhase
  error: UserErrorMessage | null
  validationWarning: string | null
  upload: (file: File) => Promise<boolean>
  replace: (file: File) => Promise<boolean>
  remove: () => Promise<boolean>
  cancel: () => void
  clearError: () => void
  handlePreviewLoadError: (imageId?: string) => void
}

function revokeUrlSafely(url: string | null): void {
  if (!url || typeof URL === 'undefined' || typeof URL.revokeObjectURL !== 'function') {
    return
  }
  try {
    URL.revokeObjectURL(url)
  } catch {
    // Ignore revocation errors in restricted/mocked environments.
  }
}

function createUrlSafely(file: File): string | null {
  if (typeof URL === 'undefined' || typeof URL.createObjectURL !== 'function') {
    return null
  }
  try {
    return URL.createObjectURL(file)
  } catch {
    return null
  }
}

function isSessionGoneError(error: unknown): error is ApiClientError {
  return (
    error instanceof ApiClientError &&
    error.status === 404 &&
    (error.code === 'session_not_found' || error.code === 'session_expired')
  )
}

/**
 * Coordinates single-image upload (`F01`/`F03`), upload-first atomic replacement
 * (`F08`), removal (`F09`), cancellation, and object-URL lifecycle cleanup.
 *
 * NOTE (C-03, R-15): Browser-side abort or client timeout does NOT guarantee
 * server-side cancellation or rollback of an upload already committed by FastAPI.
 * `previousImage` is never deleted prematurely; any orphaned session image is
 * cleaned up via session TTL expiration or explicit session deletion.
 *
 * UPLOAD-02: Every upload/replace/remove operation carries a monotonic `opId`
 * so delayed completions (including 404s) cannot clear a newer active image.
 * UPLOAD-03: Preview-load errors are matched against the active image identity.
 */
export function useDocumentUpload(): DocumentUploadState {
  const { ensureSession, markSessionExpired } = useSession()
  const { notify } = useNotifications()

  const [activeImage, setActiveImage] = useState<UploadedDocumentImage | null>(
    null,
  )
  const [localPreviewUrl, setLocalPreviewUrl] = useState<string | null>(null)
  const [phase, setPhase] = useState<UploadPhase>('idle')
  const [error, setError] = useState<UserErrorMessage | null>(null)
  const [validationWarning, setValidationWarning] = useState<string | null>(
    null,
  )

  const activeImageRef = useRef<UploadedDocumentImage | null>(null)
  const localPreviewUrlRef = useRef<string | null>(null)
  const abortControllerRef = useRef<AbortController | null>(null)
  const opIdRef = useRef(0)
  const mountedRef = useRef(true)

  const setActiveImageSync = useCallback((next: UploadedDocumentImage | null) => {
    activeImageRef.current = next
    setActiveImage(next)
  }, [])

  const swapLocalPreviewUrl = useCallback((nextUrl: string | null) => {
    const previousUrl = localPreviewUrlRef.current
    localPreviewUrlRef.current = nextUrl
    setLocalPreviewUrl(nextUrl)
    if (previousUrl && previousUrl !== nextUrl) {
      revokeUrlSafely(previousUrl)
    }
  }, [])

  useEffect(() => {
    mountedRef.current = true
    return () => {
      mountedRef.current = false
      opIdRef.current += 1
      abortControllerRef.current?.abort()
      abortControllerRef.current = null
      revokeUrlSafely(localPreviewUrlRef.current)
      localPreviewUrlRef.current = null
    }
  }, [])

  const submitFile = useCallback(
    async (file: File, isReplacement: boolean): Promise<boolean> => {
      abortControllerRef.current?.abort()
      abortControllerRef.current = null

      const validation = validateImageFile(file)
      if (!validation.valid && validation.error) {
        setError({
          title: 'Invalid File',
          message: validation.error.message,
          recoveryHint: validation.error.recoveryHint,
          retryable: false,
          actionType: 'choose_file',
          correlationId: null,
          code: validation.error.code,
        })
        setValidationWarning(null)
        // Preserve previous active image untouched on validation failure.
        return false
      }

      const opId = ++opIdRef.current
      const previousImage = activeImageRef.current
      const controller = new AbortController()
      abortControllerRef.current = controller

      const tempPreviewUrl = createUrlSafely(file)
      let committedTempUrl = false
      setError(null)
      setValidationWarning(validation.warning)
      setPhase(isReplacement && previousImage ? 'replacing' : 'uploading')

      try {
        const sessionId = await ensureSession()
        if (
          !mountedRef.current ||
          controller.signal.aborted ||
          opIdRef.current !== opId
        ) {
          return false
        }

        const response = await uploadImage(sessionId, file, controller.signal)
        if (
          !mountedRef.current ||
          controller.signal.aborted ||
          opIdRef.current !== opId
        ) {
          return false
        }

        const nextImage: UploadedDocumentImage = {
          imageId: response.image_id,
          sessionId,
          width: response.width,
          height: response.height,
          format: response.format,
          previewUrl: response.preview_url,
          fileName: file.name,
          sizeBytes: file.size,
          uploadedAt: new Date().toISOString(),
        }

        // Atomic client swap strictly after 201 Created.
        setActiveImageSync(nextImage)
        committedTempUrl = true
        swapLocalPreviewUrl(tempPreviewUrl)
        setPhase('idle')
        setError(null)

        notify({
          tone: 'success',
          title: isReplacement && previousImage ? 'Image Replaced' : 'Image Uploaded',
          message: `${file.name} is ready in the workspace.`,
          dedupeKey: 'upload-status',
        })

        // Best-effort cleanup of superseded image; failure must NOT invalidate newImage.
        if (
          previousImage &&
          previousImage.imageId !== nextImage.imageId &&
          previousImage.sessionId === sessionId
        ) {
          void deleteImage(sessionId, previousImage.imageId).catch(() => {
            if (mountedRef.current) {
              notify({
                tone: 'warning',
                title: 'Previous Image Cleanup Pending',
                message:
                  'Your new image is active, but the previous temporary file could not be deleted immediately. Session expiration will clean it up.',
                dedupeKey: 'old-image-cleanup',
              })
            }
          })
        }

        return true
      } catch (err: unknown) {
        if (!mountedRef.current || opIdRef.current !== opId) {
          return false
        }

        if (shouldSuppressError(err) || controller.signal.aborted) {
          // Intentional user cancellation: never surface as an ordinary API failure.
          setPhase('idle')
          return false
        }

        if (isSessionGoneError(err)) {
          markSessionExpired(err)
          setActiveImageSync(null)
          swapLocalPreviewUrl(null)
        }

        const mappedError = mapApiErrorToUserMessage(err)
        setError(mappedError)
        setPhase('idle')
        notify({
          tone: 'error',
          title: mappedError.title,
          message: mappedError.message,
          correlationId: mappedError.correlationId,
          dedupeKey: 'upload-error',
        })
        return false
      } finally {
        if (!committedTempUrl && tempPreviewUrl !== localPreviewUrlRef.current) {
          revokeUrlSafely(tempPreviewUrl)
        }
        if (abortControllerRef.current === controller) {
          abortControllerRef.current = null
        }
      }
    },
    [ensureSession, markSessionExpired, notify, setActiveImageSync, swapLocalPreviewUrl],
  )

  const upload = useCallback(
    (file: File) => submitFile(file, false),
    [submitFile],
  )

  const replace = useCallback(
    (file: File) => submitFile(file, true),
    [submitFile],
  )

  const cancel = useCallback(() => {
    const activeController = abortControllerRef.current
    if (activeController) {
      opIdRef.current += 1
      activeController.abort()
      abortControllerRef.current = null
      setPhase('idle')
      notify({
        tone: 'info',
        title: 'Upload Cancelled',
        message: 'The pending upload request was cancelled.',
        dedupeKey: 'upload-cancelled',
      })
    }
  }, [notify])

  const remove = useCallback(async (): Promise<boolean> => {
    abortControllerRef.current?.abort()
    abortControllerRef.current = null

    const opId = ++opIdRef.current
    const target = activeImageRef.current
    if (!target) {
      swapLocalPreviewUrl(null)
      setError(null)
      setValidationWarning(null)
      return true
    }

    const isStillOwned = (): boolean =>
      mountedRef.current &&
      opIdRef.current === opId &&
      activeImageRef.current?.imageId === target.imageId &&
      activeImageRef.current?.sessionId === target.sessionId

    setPhase('removing')
    setError(null)

    try {
      await deleteImage(target.sessionId, target.imageId)
      // UPLOAD-02: Never clear a newer active image if another operation superseded this delete.
      if (!isStillOwned()) {
        return false
      }
      setActiveImageSync(null)
      swapLocalPreviewUrl(null)
      setValidationWarning(null)
      setPhase('idle')
      notify({
        tone: 'success',
        title: 'Image Removed',
        message: 'The image was deleted from the active session.',
        dedupeKey: 'upload-status',
      })
      return true
    } catch (err: unknown) {
      // UPLOAD-02: Ignore delayed deletion errors (including 404) once superseded.
      if (!isStillOwned()) {
        return false
      }

      if (shouldSuppressError(err)) {
        setPhase('idle')
        return false
      }

      if (isSessionGoneError(err)) {
        markSessionExpired(err)
        setActiveImageSync(null)
        swapLocalPreviewUrl(null)
        setValidationWarning(null)
        setPhase('idle')
        setError(mapApiErrorToUserMessage(err))
        return true
      }

      if (err instanceof ApiClientError && err.status === 404) {
        setActiveImageSync(null)
        swapLocalPreviewUrl(null)
        setValidationWarning(null)
        setPhase('idle')
        return true
      }

      const mappedError = mapApiErrorToUserMessage(err)
      setError(mappedError)
      setPhase('idle')
      notify({
        tone: 'error',
        title: mappedError.title,
        message: mappedError.message,
        correlationId: mappedError.correlationId,
        dedupeKey: 'upload-error',
      })
      return false
    }
  }, [markSessionExpired, notify, setActiveImageSync, swapLocalPreviewUrl])

  const clearError = useCallback(() => {
    setError(null)
  }, [])

  const handlePreviewLoadError = useCallback((imageId?: string) => {
    // UPLOAD-03: Ignore preview-load errors belonging to obsolete images.
    const current = activeImageRef.current
    if (!current) {
      return
    }
    if (imageId !== undefined && current.imageId !== imageId) {
      return
    }
    setError({
      title: 'Preview Unavailable',
      message: 'The uploaded image preview could not be loaded from the backend.',
      recoveryHint:
        'Your session may have expired or the file was removed. Upload the image again or start a new session.',
      retryable: true,
      actionType: 'choose_file',
      correlationId: null,
      code: 'preview_load_failed',
    })
  }, [])

  return {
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
  }
}
