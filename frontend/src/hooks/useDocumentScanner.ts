import { useCallback, useEffect, useRef, useState } from 'react'
import {
  buildExportDownloadUrl,
  buildVariantImageUrl,
  detectDocument,
  enhanceDocument,
  exportDocument,
  scanDocument,
  updateCorners,
} from '../services/api'
import type {
  AspectMode,
  CornerPoint,
  DetectResponse,
  EnhanceRequest,
  EnhanceResponse,
  ExportFormat,
  ExportResponse,
  PdfPageSize,
  ScanRequest,
  ScanResponse,
  UploadedDocumentImage,
} from '../types/api'
import {
  mapApiErrorToUserMessage,
  shouldSuppressError,
  type UserErrorMessage,
} from '../utils/errorMessages'
import {
  buildFullFrameCorners,
  buildInsetCorners,
  cornersEqual,
  normalizeRotationDeg,
  validateQuad,
} from '../utils/geometry'

export type ScannerPhase =
  | 'idle'
  | 'detecting'
  | 'scanning'
  | 'enhancing'
  | 'exporting'
  | 'updating_corners'

export type PreviewMode = 'original' | 'warped' | 'enhanced'

export interface ExportOptions {
  format: ExportFormat
  quality?: number
  pdfPageSize?: PdfPageSize
  filename?: string
}

export interface ScanTriggerOptions {
  corners?: CornerPoint[] | null
  rotationDeg?: number
  autoAlign?: boolean
  aspectMode?: AspectMode
  trimMarginPx?: number
}

export const LIVE_PREVIEW_DEBOUNCE_MS = 150
const MAX_UNDO_HISTORY = 30

export interface UseDocumentScannerResult {
  phase: ScannerPhase
  isBusy: boolean
  detection: DetectResponse | null
  scan: ScanResponse | null
  enhancement: EnhanceResponse | null
  lastExport: ExportResponse | null
  previewMode: PreviewMode
  previewRevision: number
  activePreviewUrl: string | null
  livePreviewUrl: string | null
  isLivePreviewLoading: boolean
  statusMessage: string | null
  error: UserErrorMessage | null
  // Manual adjustment state (F45-F54)
  manualCorners: CornerPoint[] | null
  autoCorners: CornerPoint[] | null
  cornersDirty: boolean
  canUndo: boolean
  canRedo: boolean
  rotationDeg: number
  autoAlign: boolean
  aspectMode: AspectMode
  // Core actions
  detect: () => Promise<DetectResponse | null>
  runScan: (options?: ScanTriggerOptions) => Promise<ScanResponse | null>
  applyEnhancement: (request: EnhanceRequest) => Promise<EnhanceResponse | null>
  runExport: (options: ExportOptions) => Promise<ExportResponse | null>
  // Manual corner & geometry actions
  setManualCorners: (corners: CornerPoint[], pushHistory?: boolean) => void
  commitCorners: (corners?: CornerPoint[]) => Promise<boolean>
  undoCorners: () => void
  redoCorners: () => void
  resetCornersToAuto: () => void
  resetCornersToFullFrame: () => void
  resetCornersToInset: () => void
  setRotationDeg: (deg: number) => void
  setAutoAlign: (enabled: boolean) => void
  setAspectMode: (mode: AspectMode) => void
  scheduleLivePreview: (options?: ScanTriggerOptions) => void
  cancelLivePreview: () => void
  setPreviewMode: (mode: PreviewMode) => void
  clearError: () => void
  reset: () => void
}

function cloneCorners(corners: CornerPoint[]): CornerPoint[] {
  return corners.map(([x, y]) => [x, y])
}

function triggerBrowserDownload(url: string, filename: string): void {
  if (typeof document === 'undefined') {
    return
  }
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = filename
  anchor.rel = 'noopener'
  anchor.style.display = 'none'
  document.body.appendChild(anchor)
  anchor.click()
  anchor.remove()
}

export function useDocumentScanner(
  activeImage: UploadedDocumentImage | null,
): UseDocumentScannerResult {
  const [phase, setPhase] = useState<ScannerPhase>('idle')
  const [detection, setDetection] = useState<DetectResponse | null>(null)
  const [scan, setScan] = useState<ScanResponse | null>(null)
  const [enhancement, setEnhancement] = useState<EnhanceResponse | null>(null)
  const [lastExport, setLastExport] = useState<ExportResponse | null>(null)
  const [previewMode, setPreviewModeState] = useState<PreviewMode>('original')
  const [previewRevision, setPreviewRevision] = useState(0)
  const [livePreviewUrl, setLivePreviewUrl] = useState<string | null>(null)
  const [isLivePreviewLoading, setIsLivePreviewLoading] = useState(false)
  const [statusMessage, setStatusMessage] = useState<string | null>(null)
  const [error, setError] = useState<UserErrorMessage | null>(null)

  const [manualCorners, setManualCornersState] = useState<CornerPoint[] | null>(
    null,
  )
  const [autoCorners, setAutoCorners] = useState<CornerPoint[] | null>(null)
  const [cornersDirty, setCornersDirty] = useState(false)
  const [undoStack, setUndoStack] = useState<CornerPoint[][]>([])
  const [redoStack, setRedoStack] = useState<CornerPoint[][]>([])
  const [rotationDeg, setRotationDegState] = useState(0)
  const [autoAlign, setAutoAlign] = useState(false)
  const [aspectMode, setAspectMode] = useState<AspectMode>('auto')

  const abortRef = useRef<AbortController | null>(null)
  const requestSeqRef = useRef(0)
  const inFlightRef = useRef(false)
  const trackedKeyRef = useRef<string | null>(null)

  // Dedicated lifecycle refs for debounced live preview (Risk B).
  const previewAbortRef = useRef<AbortController | null>(null)
  const previewSeqRef = useRef(0)
  const previewTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null)
  const lastPreviewSigRef = useRef<string | null>(null)
  const manualCornersRef = useRef<CornerPoint[] | null>(null)

  useEffect(() => {
    manualCornersRef.current = manualCorners
  }, [manualCorners])

  const imageKey = activeImage
    ? `${activeImage.sessionId}:${activeImage.imageId}`
    : null

  const cancelLivePreview = useCallback(() => {
    if (previewTimerRef.current !== null) {
      clearTimeout(previewTimerRef.current)
      previewTimerRef.current = null
    }
    previewAbortRef.current?.abort()
    previewAbortRef.current = null
    previewSeqRef.current += 1
    setIsLivePreviewLoading(false)
  }, [])

  const clearState = useCallback(() => {
    abortRef.current?.abort()
    abortRef.current = null
    requestSeqRef.current += 1
    inFlightRef.current = false
    cancelLivePreview()
    lastPreviewSigRef.current = null
    setPhase('idle')
    setDetection(null)
    setScan(null)
    setEnhancement(null)
    setLastExport(null)
    setPreviewModeState('original')
    setLivePreviewUrl(null)
    setStatusMessage(null)
    setError(null)
    setManualCornersState(null)
    setAutoCorners(null)
    setCornersDirty(false)
    setUndoStack([])
    setRedoStack([])
    setRotationDegState(0)
    setAutoAlign(false)
    setAspectMode('auto')
  }, [cancelLivePreview])

  // Reset and abort in-flight work whenever active session/image changes.
  useEffect(() => {
    if (trackedKeyRef.current !== imageKey) {
      trackedKeyRef.current = imageKey
      clearState()
    }
  }, [imageKey, clearState])

  useEffect(() => {
    return () => {
      abortRef.current?.abort()
      abortRef.current = null
      requestSeqRef.current += 1
      inFlightRef.current = false
      if (previewTimerRef.current !== null) {
        clearTimeout(previewTimerRef.current)
        previewTimerRef.current = null
      }
      previewAbortRef.current?.abort()
      previewAbortRef.current = null
      previewSeqRef.current += 1
    }
  }, [])

  const beginRequest = useCallback((): {
    seq: number
    signal: AbortSignal
  } | null => {
    if (!activeImage || inFlightRef.current) {
      return null
    }
    inFlightRef.current = true
    const seq = requestSeqRef.current + 1
    requestSeqRef.current = seq
    const controller = new AbortController()
    abortRef.current = controller
    setError(null)
    return { seq, signal: controller.signal }
  }, [activeImage])

  const isCurrent = useCallback((seq: number, key: string): boolean => {
    return requestSeqRef.current === seq && trackedKeyRef.current === key
  }, [])

  const finishRequest = useCallback((seq: number) => {
    if (requestSeqRef.current === seq) {
      abortRef.current = null
      inFlightRef.current = false
      setPhase('idle')
    }
  }, [])

  const setManualCorners = useCallback(
    (nextCorners: CornerPoint[], pushHistory = true) => {
      const cloned = cloneCorners(nextCorners)
      const prev = manualCornersRef.current
      if (pushHistory && prev && !cornersEqual(prev, cloned)) {
        setUndoStack((stack) => [...stack.slice(-(MAX_UNDO_HISTORY - 1)), cloneCorners(prev)])
        setRedoStack([])
      }
      setManualCornersState(cloned)
      setCornersDirty(true)
    },
    [],
  )

  const undoCorners = useCallback(() => {
    setUndoStack((prevUndo) => {
      if (prevUndo.length === 0) {
        return prevUndo
      }
      const target = prevUndo[prevUndo.length - 1]
      const current = manualCornersRef.current
      if (current) {
        setRedoStack((prevRedo) => [
          ...prevRedo.slice(-(MAX_UNDO_HISTORY - 1)),
          cloneCorners(current),
        ])
      }
      setManualCornersState(cloneCorners(target))
      setCornersDirty(true)
      return prevUndo.slice(0, -1)
    })
  }, [])

  const redoCorners = useCallback(() => {
    setRedoStack((prevRedo) => {
      if (prevRedo.length === 0) {
        return prevRedo
      }
      const target = prevRedo[prevRedo.length - 1]
      const current = manualCornersRef.current
      if (current) {
        setUndoStack((prevUndo) => [
          ...prevUndo.slice(-(MAX_UNDO_HISTORY - 1)),
          cloneCorners(current),
        ])
      }
      setManualCornersState(cloneCorners(target))
      setCornersDirty(true)
      return prevRedo.slice(0, -1)
    })
  }, [])

  const resetCornersToAuto = useCallback(() => {
    if (!activeImage) {
      return
    }
    const target =
      autoCorners ?? buildInsetCorners(activeImage.width, activeImage.height, 0.05)
    setManualCorners(target, true)
  }, [activeImage, autoCorners, setManualCorners])

  const resetCornersToFullFrame = useCallback(() => {
    if (!activeImage) {
      return
    }
    setManualCorners(
      buildFullFrameCorners(activeImage.width, activeImage.height),
      true,
    )
  }, [activeImage, setManualCorners])

  const resetCornersToInset = useCallback(() => {
    if (!activeImage) {
      return
    }
    setManualCorners(
      buildInsetCorners(activeImage.width, activeImage.height, 0.1),
      true,
    )
  }, [activeImage, setManualCorners])

  const setRotationDeg = useCallback((deg: number) => {
    setRotationDegState(normalizeRotationDeg(deg))
  }, [])

  const detect = useCallback(async (): Promise<DetectResponse | null> => {
    if (!activeImage || !imageKey) {
      return null
    }
    cancelLivePreview()
    const started = beginRequest()
    if (!started) {
      return null
    }
    setPhase('detecting')
    setStatusMessage('Detecting document boundary…')

    try {
      const result = await detectDocument(
        activeImage.sessionId,
        activeImage.imageId,
        started.signal,
      )
      if (!isCurrent(started.seq, imageKey)) {
        return null
      }
      setDetection(result)
      setAutoCorners(cloneCorners(result.corners))
      setManualCornersState(cloneCorners(result.corners))
      setCornersDirty(false)
      setUndoStack([])
      setRedoStack([])
      setPreviewModeState('original')
      setStatusMessage(
        result.auto_detected
          ? `Document detected (${Math.round(result.confidence * 100)}% confidence, provisional baseline).`
          : 'Automatic boundary uncertain — safe fallback boundary applied.',
      )
      return result
    } catch (err) {
      if (!isCurrent(started.seq, imageKey) || shouldSuppressError(err)) {
        return null
      }
      setError(mapApiErrorToUserMessage(err))
      setStatusMessage(null)
      return null
    } finally {
      finishRequest(started.seq)
    }
  }, [activeImage, imageKey, cancelLivePreview, beginRequest, isCurrent, finishRequest])

  const commitCorners = useCallback(
    async (cornersOverride?: CornerPoint[]): Promise<boolean> => {
      if (!activeImage || !imageKey) {
        return false
      }
      const target = cornersOverride ?? manualCornersRef.current
      if (!target) {
        return false
      }
      const validation = validateQuad(target, activeImage.width, activeImage.height)
      if (!validation.valid) {
        setError({
          title: 'Invalid document boundary',
          message: validation.reason ?? 'The selected corners are invalid.',
          recoveryHint: 'Adjust the corners to form a convex quadrilateral inside the image.',
          actionType: 'none',
          retryable: false,
          correlationId: null,
          code: 'invalid_quad',
        })
        return false
      }

      cancelLivePreview()
      const started = beginRequest()
      if (!started) {
        return false
      }
      setPhase('updating_corners')
      setStatusMessage('Saving document corners…')

      try {
        const res = await updateCorners(
          activeImage.sessionId,
          activeImage.imageId,
          target,
          started.signal,
        )
        if (!isCurrent(started.seq, imageKey)) {
          return false
        }
        setManualCornersState(cloneCorners(res.corners))
        setCornersDirty(false)
        setEnhancement(null)
        setLastExport(null)
        setStatusMessage('Manual corners saved.')
        return true
      } catch (err) {
        if (!isCurrent(started.seq, imageKey) || shouldSuppressError(err)) {
          return false
        }
        setError(mapApiErrorToUserMessage(err))
        setStatusMessage(null)
        return false
      } finally {
        finishRequest(started.seq)
      }
    },
    [activeImage, imageKey, cancelLivePreview, beginRequest, isCurrent, finishRequest],
  )

  const runScan = useCallback(
    async (options?: ScanTriggerOptions): Promise<ScanResponse | null> => {
      if (!activeImage || !imageKey) {
        return null
      }
      const chosenCorners =
        options?.corners !== undefined
          ? options.corners
          : cornersDirty
            ? manualCornersRef.current
            : detection && detection.auto_detected
              ? detection.corners
              : null

      if (chosenCorners) {
        const validation = validateQuad(
          chosenCorners,
          activeImage.width,
          activeImage.height,
        )
        if (!validation.valid) {
          setError({
            title: 'Invalid document boundary',
            message: validation.reason ?? 'The selected corners are invalid.',
            recoveryHint: 'Adjust the corners to form a convex quadrilateral inside the image.',
            actionType: 'none',
            retryable: false,
            correlationId: null,
            code: 'invalid_quad',
          })
          return null
        }
      }

      cancelLivePreview()
      const started = beginRequest()
      if (!started) {
        return null
      }
      setPhase('scanning')
      setStatusMessage('Perspective-correcting document…')

      try {
        const body: ScanRequest = {}
        if (chosenCorners) {
          body.corners = chosenCorners
        }
        const effRot = normalizeRotationDeg(options?.rotationDeg ?? rotationDeg)
        const effAlign = options?.autoAlign ?? autoAlign
        const effAspect = options?.aspectMode ?? aspectMode
        if (effRot !== 0) {
          body.rotation_deg = effRot
        }
        if (effAlign) {
          body.auto_align = true
        }
        if (effAspect !== 'auto') {
          body.aspect_mode = effAspect
        }
        if (options?.trimMarginPx && options.trimMarginPx > 0) {
          body.trim_margin_px = options.trimMarginPx
        }

        const result = await scanDocument(
          activeImage.sessionId,
          activeImage.imageId,
          body,
          started.signal,
        )
        if (!isCurrent(started.seq, imageKey)) {
          return null
        }
        setScan(result)
        setEnhancement(null)
        setLastExport(null)
        setLivePreviewUrl(null)
        lastPreviewSigRef.current = null
        setCornersDirty(false)
        setPreviewRevision((prev) => prev + 1)
        setPreviewModeState('warped')
        setStatusMessage(`Scan complete (${result.width} × ${result.height} px).`)
        return result
      } catch (err) {
        if (!isCurrent(started.seq, imageKey) || shouldSuppressError(err)) {
          return null
        }
        setError(mapApiErrorToUserMessage(err))
        setStatusMessage(null)
        return null
      } finally {
        finishRequest(started.seq)
      }
    },
    [
      activeImage,
      imageKey,
      detection,
      cornersDirty,
      rotationDeg,
      autoAlign,
      aspectMode,
      cancelLivePreview,
      beginRequest,
      isCurrent,
      finishRequest,
    ],
  )

  const scheduleLivePreview = useCallback(
    (options?: ScanTriggerOptions) => {
      if (!activeImage || !imageKey) {
        return
      }
      const chosenCorners =
        options?.corners !== undefined
          ? options.corners
          : manualCornersRef.current ??
            (detection && detection.auto_detected ? detection.corners : null)

      if (chosenCorners) {
        const check = validateQuad(chosenCorners, activeImage.width, activeImage.height)
        if (!check.valid) {
          cancelLivePreview()
          return
        }
      }

      const effRot = normalizeRotationDeg(options?.rotationDeg ?? rotationDeg)
      const effAlign = options?.autoAlign ?? autoAlign
      const effAspect = options?.aspectMode ?? aspectMode
      const sig = JSON.stringify({
        k: imageKey,
        c: chosenCorners,
        r: effRot,
        a: effAlign,
        m: effAspect,
      })

      if (sig === lastPreviewSigRef.current) {
        return
      }

      if (previewTimerRef.current !== null) {
        clearTimeout(previewTimerRef.current)
      }
      previewAbortRef.current?.abort()
      const seq = previewSeqRef.current + 1
      previewSeqRef.current = seq

      previewTimerRef.current = setTimeout(() => {
        previewTimerRef.current = null
        if (previewSeqRef.current !== seq || trackedKeyRef.current !== imageKey) {
          return
        }
        const controller = new AbortController()
        previewAbortRef.current = controller
        setIsLivePreviewLoading(true)

        const body: ScanRequest = {
          preview_only: true,
          rotation_deg: effRot,
          auto_align: effAlign,
          aspect_mode: effAspect,
        }
        if (chosenCorners) {
          body.corners = chosenCorners
        }

        void scanDocument(
          activeImage.sessionId,
          activeImage.imageId,
          body,
          controller.signal,
        )
          .then((result) => {
            if (
              previewSeqRef.current !== seq ||
              trackedKeyRef.current !== imageKey
            ) {
              return
            }
            lastPreviewSigRef.current = sig
            setLivePreviewUrl(result.preview_url)
          })
          .catch(() => {
            // Silently ignore superseded/aborted live preview failures.
          })
          .finally(() => {
            if (previewSeqRef.current === seq) {
              previewAbortRef.current = null
              setIsLivePreviewLoading(false)
            }
          })
      }, LIVE_PREVIEW_DEBOUNCE_MS)
    },
    [
      activeImage,
      imageKey,
      detection,
      rotationDeg,
      autoAlign,
      aspectMode,
      cancelLivePreview,
    ],
  )

  const applyEnhancement = useCallback(
    async (request: EnhanceRequest): Promise<EnhanceResponse | null> => {
      if (!activeImage || !imageKey || !scan) {
        return null
      }
      const started = beginRequest()
      if (!started) {
        return null
      }
      setPhase('enhancing')
      setStatusMessage(`Applying ${request.mode} enhancement…`)

      try {
        const result = await enhanceDocument(
          activeImage.sessionId,
          activeImage.imageId,
          request,
          started.signal,
        )
        if (!isCurrent(started.seq, imageKey)) {
          return null
        }
        setEnhancement(result)
        setLastExport(null)
        setPreviewRevision((prev) => prev + 1)
        setPreviewModeState('enhanced')
        setStatusMessage(`Applied ${result.applied_params.mode} enhancement.`)
        return result
      } catch (err) {
        if (!isCurrent(started.seq, imageKey) || shouldSuppressError(err)) {
          return null
        }
        setError(mapApiErrorToUserMessage(err))
        setStatusMessage(null)
        return null
      } finally {
        finishRequest(started.seq)
      }
    },
    [activeImage, imageKey, scan, beginRequest, isCurrent, finishRequest],
  )

  const runExport = useCallback(
    async (options: ExportOptions): Promise<ExportResponse | null> => {
      if (!activeImage || !imageKey || !scan) {
        return null
      }
      const started = beginRequest()
      if (!started) {
        return null
      }
      setPhase('exporting')
      setStatusMessage(`Preparing ${options.format.toUpperCase()} export…`)

      try {
        const trimmedName = options.filename?.trim()
        const result = await exportDocument(
          activeImage.sessionId,
          {
            image_id: activeImage.imageId,
            format: options.format,
            quality: options.quality ?? 90,
            pdf_page_size: options.pdfPageSize ?? 'auto',
            filename: trimmedName ? trimmedName : null,
          },
          started.signal,
        )
        if (!isCurrent(started.seq, imageKey)) {
          return null
        }
        setLastExport(result)
        const downloadUrl = buildExportDownloadUrl(
          activeImage.sessionId,
          result.export_id,
        )
        triggerBrowserDownload(downloadUrl, result.filename)
        setStatusMessage(`Export ready: ${result.filename}`)
        return result
      } catch (err) {
        if (!isCurrent(started.seq, imageKey) || shouldSuppressError(err)) {
          return null
        }
        setError(mapApiErrorToUserMessage(err))
        setStatusMessage(null)
        return null
      } finally {
        finishRequest(started.seq)
      }
    },
    [activeImage, imageKey, scan, beginRequest, isCurrent, finishRequest],
  )

  const setPreviewMode = useCallback(
    (mode: PreviewMode) => {
      if (mode === 'warped' && !scan) {
        return
      }
      if (mode === 'enhanced' && !enhancement) {
        return
      }
      setPreviewModeState(mode)
    },
    [scan, enhancement],
  )

  const clearError = useCallback(() => {
    setError(null)
  }, [])

  let activePreviewUrl: string | null = null
  if (activeImage) {
    if (previewMode === 'enhanced' && enhancement) {
      const base = buildVariantImageUrl(
        activeImage.sessionId,
        activeImage.imageId,
        'enhanced_preview',
      )
      activePreviewUrl = `${base}&rev=${previewRevision}`
    } else if (previewMode === 'warped' && scan) {
      const base = buildVariantImageUrl(
        activeImage.sessionId,
        activeImage.imageId,
        'warped_preview',
      )
      activePreviewUrl = `${base}&rev=${previewRevision}`
    }
  }

  return {
    phase,
    isBusy: phase !== 'idle',
    detection,
    scan,
    enhancement,
    lastExport,
    previewMode,
    previewRevision,
    activePreviewUrl,
    livePreviewUrl,
    isLivePreviewLoading,
    statusMessage,
    error,
    manualCorners,
    autoCorners,
    cornersDirty,
    canUndo: undoStack.length > 0,
    canRedo: redoStack.length > 0,
    rotationDeg,
    autoAlign,
    aspectMode,
    detect,
    runScan,
    applyEnhancement,
    runExport,
    setManualCorners,
    commitCorners,
    undoCorners,
    redoCorners,
    resetCornersToAuto,
    resetCornersToFullFrame,
    resetCornersToInset,
    setRotationDeg,
    setAutoAlign,
    setAspectMode,
    scheduleLivePreview,
    cancelLivePreview,
    setPreviewMode,
    clearError,
    reset: clearState,
  }
}
