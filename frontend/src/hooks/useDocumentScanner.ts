import { useCallback, useEffect, useRef, useState } from 'react'
import {
  buildExportDownloadUrl,
  buildVariantImageUrl,
  detectDocument,
  enhanceDocument,
  exportDocument,
  scanDocument,
} from '../services/api'
import type {
  DetectResponse,
  EnhanceRequest,
  EnhanceResponse,
  ExportFormat,
  ExportResponse,
  PdfPageSize,
  ScanResponse,
  UploadedDocumentImage,
} from '../types/api'
import {
  mapApiErrorToUserMessage,
  shouldSuppressError,
  type UserErrorMessage,
} from '../utils/errorMessages'

export type ScannerPhase =
  | 'idle'
  | 'detecting'
  | 'scanning'
  | 'enhancing'
  | 'exporting'

export type PreviewMode = 'original' | 'warped' | 'enhanced'

export interface ExportOptions {
  format: ExportFormat
  quality?: number
  pdfPageSize?: PdfPageSize
  filename?: string
}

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
  statusMessage: string | null
  error: UserErrorMessage | null
  detect: () => Promise<DetectResponse | null>
  runScan: () => Promise<ScanResponse | null>
  applyEnhancement: (request: EnhanceRequest) => Promise<EnhanceResponse | null>
  runExport: (options: ExportOptions) => Promise<ExportResponse | null>
  setPreviewMode: (mode: PreviewMode) => void
  clearError: () => void
  reset: () => void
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
  const [statusMessage, setStatusMessage] = useState<string | null>(null)
  const [error, setError] = useState<UserErrorMessage | null>(null)

  const abortRef = useRef<AbortController | null>(null)
  const requestSeqRef = useRef(0)
  const inFlightRef = useRef(false)
  const trackedKeyRef = useRef<string | null>(null)

  const imageKey = activeImage
    ? `${activeImage.sessionId}:${activeImage.imageId}`
    : null

  const clearState = useCallback(() => {
    abortRef.current?.abort()
    abortRef.current = null
    requestSeqRef.current += 1
    inFlightRef.current = false
    setPhase('idle')
    setDetection(null)
    setScan(null)
    setEnhancement(null)
    setLastExport(null)
    setPreviewModeState('original')
    setStatusMessage(null)
    setError(null)
  }, [])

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

  const detect = useCallback(async (): Promise<DetectResponse | null> => {
    if (!activeImage || !imageKey) {
      return null
    }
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
  }, [activeImage, imageKey, beginRequest, isCurrent, finishRequest])

  const runScan = useCallback(async (): Promise<ScanResponse | null> => {
    if (!activeImage || !imageKey) {
      return null
    }
    const started = beginRequest()
    if (!started) {
      return null
    }
    setPhase('scanning')
    setStatusMessage('Perspective-correcting document…')

    try {
      const body =
        detection && detection.auto_detected
          ? { corners: detection.corners }
          : {}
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
  }, [activeImage, imageKey, detection, beginRequest, isCurrent, finishRequest])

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
    statusMessage,
    error,
    detect,
    runScan,
    applyEnhancement,
    runExport,
    setPreviewMode,
    clearError,
    reset: clearState,
  }
}
