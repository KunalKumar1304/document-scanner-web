import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from 'react'
import {
  ApiClientError,
  cancelBatch as cancelBatchApi,
  createBatch as createBatchApi,
  getBatchStatus as getBatchStatusApi,
  getPages as getPagesApi,
  listBatches as listBatchesApi,
  retryBatch as retryBatchApi,
  updatePages as updatePagesApi,
  uploadImagesBatch,
} from '../services/api'
import {
  TERMINAL_BATCH_STATUSES,
  type BatchCreateRequest,
  type BatchScanConfig,
  type BatchStatus,
  type BatchStatusResponse,
  type EnhanceRequest,
  type ImageUploadResponse,
  type PageResponse,
  type PageRotation,
} from '../types/api'
import {
  MAX_BATCH_UPLOAD_FILES,
  validateBatchSelection,
} from '../utils/batchValidation'
import {
  mapApiErrorToUserMessage,
  shouldSuppressError,
  type UserErrorMessage,
} from '../utils/errorMessages'
import { useNotifications } from './NotificationContext'
import { useSession } from './SessionContext'

export type UploadQueueItemStatus =
  | 'validating'
  | 'uploading'
  | 'uploaded'
  | 'rejected'

export interface UploadQueueItem {
  id: string
  file: File
  fileName: string
  sizeBytes: number
  status: UploadQueueItemStatus
  image: ImageUploadResponse | null
  error: UserErrorMessage | null
  warning: string | null
  retryable: boolean
  uploadedAt: string | null
}

export type PollingStatus =
  | 'idle'
  | 'polling'
  | 'paused_hidden'
  | 'backoff'
  | 'stopped'

export interface SubmitBatchOptions {
  imageIds: string[]
  scanConfig?: BatchScanConfig
  enhanceConfig?: EnhanceRequest | null
  addToPages?: boolean
  presetName?: string | null
}

export interface RemovedPagesSnapshot {
  pages: PageResponse[]
  restoreEntries: Array<{ imageId: string; insertIndex: number }>
}

export interface MultiPageContextValue {
  pages: PageResponse[]
  batches: BatchStatusResponse[]
  activeBatch: BatchStatusResponse | null
  uploadQueue: UploadQueueItem[]
  selectedPageIds: string[]
  pendingEditImageId: string | null
  lastRemovedPages: RemovedPagesSnapshot | null
  isLoadingPages: boolean
  isSubmittingBatch: boolean
  isSessionClosing: boolean
  error: UserErrorMessage | null
  chunkNotice: string | null
  pollingState: PollingStatus
  pollingIntervalMs: number | null
  pollingBackoffSeconds: number | null
  lastPollError: UserErrorMessage | null
  uploadFiles: (files: readonly File[]) => Promise<void>
  registerUploadedImage: (file: File, image: ImageUploadResponse) => void
  retryUploadItem: (itemId: string) => Promise<void>
  dismissUploadItem: (itemId: string) => void
  clearCompletedUploads: () => void
  submitBatch: (options: SubmitBatchOptions) => Promise<BatchStatusResponse | null>
  cancelBatch: (batchId: string) => Promise<boolean>
  retryBatch: (
    batchId: string,
    imageIds?: string[],
  ) => Promise<BatchStatusResponse | null>
  refreshPages: () => Promise<void>
  refreshBatches: () => Promise<void>
  addUploadedImagesToPages: (imageIds: string[]) => Promise<boolean>
  insertPages: (
    imageIds: string[],
    insertIndex?: number | null,
  ) => Promise<boolean>
  reorderPages: (pageOrder: string[]) => Promise<boolean>
  removePages: (pageIds: string[]) => Promise<boolean>
  undoRemovePages: () => Promise<boolean>
  replacePage: (
    pageId: string,
    imageId: string,
    preserveRotation?: boolean,
  ) => Promise<boolean>
  rotatePages: (pageIds: string[], deltaDeg: number) => Promise<boolean>
  setActiveBatchId: (batchId: string | null) => void
  setSelectedPageIds: (pageIds: string[]) => void
  setPendingEditImageId: (imageId: string | null) => void
  clearError: () => void
}

const POLL_FAST_MS = 1_000
const POLL_SLOW_MS = 2_000
const POLL_STALL_THRESHOLD_MS = 10_000
const POLL_MAX_BACKOFF_MS = 15_000
const TERMINAL_STATUS_SET = new Set<string>(TERMINAL_BATCH_STATUSES)

function isTerminalBatchStatus(status: BatchStatus): boolean {
  return TERMINAL_STATUS_SET.has(status)
}

function isSessionGoneError(error: unknown): error is ApiClientError {
  return (
    error instanceof ApiClientError &&
    error.status === 404 &&
    (error.code === 'session_not_found' || error.code === 'session_expired')
  )
}

function buildProgressSignature(batch: BatchStatusResponse): string {
  const itemStates = batch.items.map((item) => item.status).join(',')
  const p = batch.progress
  return `${batch.status}|${p.queued_count}|${p.processing_count}|${p.completed_count}|${p.needs_review_count}|${p.failed_count}|${p.cancelled_count}|${p.percent}|${itemStates}`
}

function makeQueueId(seq: number): string {
  return `upload-${seq}`
}

function upsertBatch(
  current: BatchStatusResponse[],
  next: BatchStatusResponse,
): BatchStatusResponse[] {
  const idx = current.findIndex((b) => b.batch_id === next.batch_id)
  if (idx < 0) {
    return [next, ...current]
  }
  const copy = current.slice()
  copy[idx] = next
  return copy
}

function makeValidationUserError(
  code: string,
  message: string,
  recoveryHint: string,
): UserErrorMessage {
  return {
    title: 'Invalid File',
    message,
    recoveryHint,
    retryable: false,
    actionType: 'choose_file',
    correlationId: null,
    code,
  }
}

const MultiPageContext = createContext<MultiPageContextValue | null>(null)

export interface MultiPageProviderProps {
  children: ReactNode
}

export function MultiPageProvider({ children }: MultiPageProviderProps) {
  const {
    sessionId,
    status: sessionStatus,
    ensureSession,
    markSessionExpired,
  } = useSession()
  const { notify } = useNotifications()

  const [pages, setPages] = useState<PageResponse[]>([])
  const [batches, setBatches] = useState<BatchStatusResponse[]>([])
  const [activeBatchId, setActiveBatchIdState] = useState<string | null>(null)
  const [uploadQueue, setUploadQueue] = useState<UploadQueueItem[]>([])
  const [selectedPageIds, setSelectedPageIds] = useState<string[]>([])
  const [pendingEditImageId, setPendingEditImageId] = useState<string | null>(
    null,
  )
  const [lastRemovedPages, setLastRemovedPages] =
    useState<RemovedPagesSnapshot | null>(null)
  const [isLoadingPages, setIsLoadingPages] = useState(false)
  const [isSubmittingBatch, setIsSubmittingBatch] = useState(false)
  const [error, setError] = useState<UserErrorMessage | null>(null)
  const [chunkNotice, setChunkNotice] = useState<string | null>(null)
  const [pollingState, setPollingState] = useState<PollingStatus>('idle')
  const [pollingIntervalMs, setPollingIntervalMs] = useState<number | null>(
    null,
  )
  const [pollingBackoffSeconds, setPollingBackoffSeconds] = useState<
    number | null
  >(null)
  const [lastPollError, setLastPollError] = useState<UserErrorMessage | null>(
    null,
  )

  const mountedRef = useRef(true)
  const epochRef = useRef(0)
  const queueSeqRef = useRef(0)
  const prevSessionIdRef = useRef<string | null>(sessionId)
  const sessionIdRef = useRef<string | null>(sessionId)
  const hydratedSessionRef = useRef<string | null>(null)
  const pagesMutationSeqRef = useRef(0)
  const batchesMutationSeqRef = useRef(0)
  const mutatedPagesEpochRef = useRef(-1)
  const mutatedBatchesEpochRef = useRef(-1)
  const pagesRef = useRef<PageResponse[]>([])
  const lastCommittedPagesRef = useRef<PageResponse[]>([])
  const lastRemovedPagesRef = useRef<RemovedPagesSnapshot | null>(null)
  const pendingRemoveCountRef = useRef(0)
  const batchesRef = useRef<BatchStatusResponse[]>([])
  const activeBatchIdRef = useRef<string | null>(null)
  const uploadQueueRef = useRef<UploadQueueItem[]>([])

  const uploadControllersRef = useRef<Set<AbortController>>(new Set())
  const actionControllersRef = useRef<Set<AbortController>>(new Set())
  const pageOpQueueRef = useRef<Promise<void>>(Promise.resolve())
  const pollControllerRef = useRef<AbortController | null>(null)
  const pollTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null)
  const retryBackoffMsRef = useRef(0)
  const lastSignatureRef = useRef<Record<string, { sig: string; changedAt: number }>>({})
  const pollingLoopTokenRef = useRef(0)

  useEffect(() => {
    sessionIdRef.current = sessionId
  }, [sessionId])

  useEffect(() => {
    pagesRef.current = pages
  }, [pages])

  useEffect(() => {
    lastRemovedPagesRef.current = lastRemovedPages
  }, [lastRemovedPages])

  useEffect(() => {
    batchesRef.current = batches
  }, [batches])

  useEffect(() => {
    activeBatchIdRef.current = activeBatchId
  }, [activeBatchId])

  useEffect(() => {
    uploadQueueRef.current = uploadQueue
  }, [uploadQueue])

  const clearPollTimer = useCallback(() => {
    if (pollTimerRef.current !== null) {
      clearTimeout(pollTimerRef.current)
      pollTimerRef.current = null
    }
  }, [])

  const abortAllRequests = useCallback(() => {
    clearPollTimer()
    pollingLoopTokenRef.current += 1
    pollControllerRef.current?.abort()
    pollControllerRef.current = null
    for (const controller of uploadControllersRef.current) {
      controller.abort()
    }
    uploadControllersRef.current.clear()
    for (const controller of actionControllersRef.current) {
      controller.abort()
    }
    actionControllersRef.current.clear()
  }, [clearPollTimer])

  const resetAllState = useCallback(() => {
    epochRef.current += 1
    abortAllRequests()
    pageOpQueueRef.current = Promise.resolve()
    pendingRemoveCountRef.current = 0
    hydratedSessionRef.current = null
    pagesMutationSeqRef.current += 1
    batchesMutationSeqRef.current += 1
    retryBackoffMsRef.current = 0
    lastSignatureRef.current = {}
    pagesRef.current = []
    lastCommittedPagesRef.current = []
    lastRemovedPagesRef.current = null
    batchesRef.current = []
    activeBatchIdRef.current = null
    uploadQueueRef.current = []
    if (!mountedRef.current) {
      return
    }
    setPages([])
    setBatches([])
    setActiveBatchIdState(null)
    setUploadQueue([])
    setSelectedPageIds([])
    setPendingEditImageId(null)
    setLastRemovedPages(null)
    setIsLoadingPages(false)
    setIsSubmittingBatch(false)
    setError(null)
    setChunkNotice(null)
    setPollingState('idle')
    setPollingIntervalMs(null)
    setPollingBackoffSeconds(null)
    setLastPollError(null)
  }, [abortAllRequests])

  // Track unmount cleanup unconditionally.
  useEffect(() => {
    mountedRef.current = true
    return () => {
      mountedRef.current = false
      epochRef.current += 1
      hydratedSessionRef.current = null
      abortAllRequests()
    }
  }, [abortAllRequests])

  // Subscribe to SessionContext lifecycle transitions and clear stale epoch state.
  useEffect(() => {
    const previousId = prevSessionIdRef.current
    prevSessionIdRef.current = sessionId
    const sessionChanged = previousId !== null && sessionId !== previousId
    const sessionEnded =
      sessionStatus === 'expired' ||
      (previousId !== null && sessionStatus === 'idle')

    if (sessionChanged || sessionEnded) {
      resetAllState()
    }
    sessionIdRef.current = sessionId
  }, [sessionId, sessionStatus, resetAllState])

  const isEpochCurrent = useCallback((opEpoch: number): boolean => {
    return mountedRef.current && epochRef.current === opEpoch
  }, [])

  const registerActionController = useCallback((): AbortController => {
    const controller = new AbortController()
    actionControllersRef.current.add(controller)
    return controller
  }, [])

  // Serialize all intra-tab page reads/mutations strictly in FIFO initiation
  // order so backend PUT /pages actions cannot reorder over the network
  // (S5-R02). Residual note: API-18 has no ETag/revision precondition, so
  // external tabs or batch workers (add_to_pages=true) still reconcile via
  // refreshPages().
  const enqueuePageOp = useCallback(
    <T,>(work: () => Promise<T>): Promise<T> => {
      const run = pageOpQueueRef.current.then(work, work)
      pageOpQueueRef.current = run.then(
        () => undefined,
        () => undefined,
      )
      return run
    },
    [],
  )

  const releaseActionController = useCallback((controller: AbortController) => {
    actionControllersRef.current.delete(controller)
  }, [])

  const refreshPages = useCallback(async (): Promise<void> => {
    const sid = sessionIdRef.current
    if (!sid) {
      return
    }
    const opEpoch = epochRef.current
    const seq = ++pagesMutationSeqRef.current
    const controller = registerActionController()
    setIsLoadingPages(true)
    return enqueuePageOp(async () => {
      try {
        if (!isEpochCurrent(opEpoch) || controller.signal.aborted) {
          return
        }
        const response = await getPagesApi(sid, controller.signal)
        if (!isEpochCurrent(opEpoch) || controller.signal.aborted) {
          return
        }
        lastCommittedPagesRef.current = response.pages
        mutatedPagesEpochRef.current = opEpoch
        if (pagesMutationSeqRef.current !== seq) {
          return
        }
        pagesRef.current = response.pages
        setPages(response.pages)
      } catch (err: unknown) {
        if (!isEpochCurrent(opEpoch) || shouldSuppressError(err)) {
          return
        }
        if (isSessionGoneError(err)) {
          markSessionExpired(err)
          return
        }
        if (pagesMutationSeqRef.current === seq) {
          pagesRef.current = lastCommittedPagesRef.current
          setPages(lastCommittedPagesRef.current)
          setError(mapApiErrorToUserMessage(err))
        }
      } finally {
        releaseActionController(controller)
        if (isEpochCurrent(opEpoch) && pagesMutationSeqRef.current === seq) {
          setIsLoadingPages(false)
        }
      }
    })
  }, [
    enqueuePageOp,
    isEpochCurrent,
    markSessionExpired,
    registerActionController,
    releaseActionController,
  ])

  const refreshBatches = useCallback(async (): Promise<void> => {
    const sid = sessionIdRef.current
    if (!sid) {
      return
    }
    const opEpoch = epochRef.current
    const seq = ++batchesMutationSeqRef.current
    const controller = registerActionController()
    try {
      const response = await listBatchesApi(sid, controller.signal)
      if (
        !isEpochCurrent(opEpoch) ||
        controller.signal.aborted ||
        batchesMutationSeqRef.current !== seq
      ) {
        return
      }
      mutatedBatchesEpochRef.current = opEpoch
      batchesRef.current = response.batches
      setBatches(response.batches)
      if (
        response.batches.length > 0 &&
        (!activeBatchIdRef.current ||
          !response.batches.some((b) => b.batch_id === activeBatchIdRef.current))
      ) {
        const firstId = response.batches[0].batch_id
        activeBatchIdRef.current = firstId
        setActiveBatchIdState(firstId)
      }
    } catch (err: unknown) {
      if (!isEpochCurrent(opEpoch) || shouldSuppressError(err)) {
        return
      }
      if (isSessionGoneError(err)) {
        markSessionExpired(err)
        return
      }
      if (batchesMutationSeqRef.current === seq) {
        setError(mapApiErrorToUserMessage(err))
      }
    } finally {
      releaseActionController(controller)
    }
  }, [
    isEpochCurrent,
    markSessionExpired,
    registerActionController,
    releaseActionController,
  ])

  const uploadSingleChunk = useCallback(
    async (
      sid: string,
      chunkItems: Array<{ id: string; file: File }>,
      opEpoch: number,
    ): Promise<void> => {
      const itemIds = new Set(chunkItems.map((entry) => entry.id))
      const controller = new AbortController()
      uploadControllersRef.current.add(controller)

      if (isEpochCurrent(opEpoch)) {
        setUploadQueue((prev) =>
          prev.map((item) =>
            itemIds.has(item.id)
              ? { ...item, status: 'uploading', error: null, retryable: false }
              : item,
          ),
        )
      }

      try {
        const response = await uploadImagesBatch(
          sid,
          chunkItems.map((entry) => entry.file),
          controller.signal,
        )
        if (!isEpochCurrent(opEpoch) || controller.signal.aborted) {
          return
        }

        const resultByIndex = new Map(
          response.results.map((result) => [result.index, result]),
        )
        const nowIso = new Date().toISOString()

        setUploadQueue((prev) =>
          prev.map((item) => {
            const idx = chunkItems.findIndex((entry) => entry.id === item.id)
            if (idx < 0) {
              return item
            }
            const res = resultByIndex.get(idx)
            if (!res) {
              return {
                ...item,
                status: 'rejected',
                error: {
                  title: 'Upload Response Missing',
                  message: 'The backend did not return a result for this file.',
                  recoveryHint: 'Retry uploading this file.',
                  retryable: true,
                  actionType: 'retry',
                  correlationId: null,
                  code: 'invalid_response',
                },
                retryable: true,
              }
            }
            if (res.status === 'succeeded' && res.image) {
              return {
                ...item,
                status: 'uploaded',
                image: res.image,
                error: null,
                retryable: false,
                uploadedAt: nowIso,
              }
            }
            const itemError = new ApiClientError({
              message: res.error?.message ?? 'File upload failed validation.',
              code: res.error?.code ?? 'unsupported_format',
              status: 422,
              correlationId: res.error?.correlation_id ?? null,
            })
            return {
              ...item,
              status: 'rejected',
              image: null,
              error: mapApiErrorToUserMessage(itemError),
              retryable: false,
            }
          }),
        )

        if (response.failed_count > 0) {
          notify({
            tone: 'warning',
            title: 'Some Files Were Rejected',
            message: `${response.succeeded_count} uploaded, ${response.failed_count} rejected.`,
            dedupeKey: 'batch-upload-partial',
          })
        } else if (response.succeeded_count > 0) {
          notify({
            tone: 'success',
            title: 'Files Uploaded',
            message: `${response.succeeded_count} image(s) ready for batch scanning.`,
            dedupeKey: 'batch-upload-success',
          })
        }
      } catch (err: unknown) {
        if (!isEpochCurrent(opEpoch) || shouldSuppressError(err)) {
          return
        }
        if (isSessionGoneError(err)) {
          markSessionExpired(err)
          return
        }
        const mapped = mapApiErrorToUserMessage(err)
        setError(mapped)
        setUploadQueue((prev) =>
          prev.map((item) =>
            itemIds.has(item.id)
              ? {
                  ...item,
                  status: 'rejected',
                  error: mapped,
                  retryable: mapped.retryable,
                }
              : item,
          ),
        )
      } finally {
        uploadControllersRef.current.delete(controller)
      }
    },
    [isEpochCurrent, markSessionExpired, notify],
  )

  const uploadFiles = useCallback(
    async (files: readonly File[]): Promise<void> => {
      if (files.length === 0) {
        return
      }
      const opEpoch = epochRef.current
      const validation = validateBatchSelection(files, {
        maxFilesPerChunk: MAX_BATCH_UPLOAD_FILES,
      })

      setError(null)
      if (validation.exceedsChunkLimit) {
        const chunkMsg =
          validation.chunkCount > 1
            ? `Selected ${files.length} files. Valid files will be uploaded sequentially in ${validation.chunkCount} requests of up to ${MAX_BATCH_UPLOAD_FILES} files each.`
            : `Selected ${files.length} files (limit is ${MAX_BATCH_UPLOAD_FILES} per upload request). Uploading the ${validation.acceptedCount} valid file(s).`
        setChunkNotice(chunkMsg)
      } else {
        setChunkNotice(null)
      }

      const queuedItems: UploadQueueItem[] = []
      const validEntries: Array<{ id: string; file: File }> = []

      for (const item of validation.results) {
        queueSeqRef.current += 1
        const id = makeQueueId(queueSeqRef.current)
        if (!item.valid && item.error) {
          queuedItems.push({
            id,
            file: item.file,
            fileName: item.file.name,
            sizeBytes: item.file.size,
            status: 'rejected',
            image: null,
            error: makeValidationUserError(
              item.error.code,
              item.error.message,
              item.error.recoveryHint,
            ),
            warning: null,
            retryable: false,
            uploadedAt: null,
          })
        } else {
          queuedItems.push({
            id,
            file: item.file,
            fileName: item.file.name,
            sizeBytes: item.file.size,
            status: 'validating',
            image: null,
            error: null,
            warning: item.warning,
            retryable: false,
            uploadedAt: null,
          })
          validEntries.push({ id, file: item.file })
        }
      }

      setUploadQueue((prev) => [...prev, ...queuedItems])

      if (validEntries.length === 0) {
        return
      }

      let sid: string
      try {
        sid = await ensureSession()
      } catch (err: unknown) {
        if (!isEpochCurrent(opEpoch) || shouldSuppressError(err)) {
          return
        }
        const mapped = mapApiErrorToUserMessage(err)
        const validIds = new Set(validEntries.map((entry) => entry.id))
        setError(mapped)
        setUploadQueue((prev) =>
          prev.map((item) =>
            validIds.has(item.id)
              ? {
                  ...item,
                  status: 'rejected',
                  error: mapped,
                  retryable: mapped.retryable,
                }
              : item,
          ),
        )
        return
      }

      if (!isEpochCurrent(opEpoch)) {
        return
      }
      sessionIdRef.current = sid

      for (
        let start = 0;
        start < validEntries.length;
        start += MAX_BATCH_UPLOAD_FILES
      ) {
        if (!isEpochCurrent(opEpoch)) {
          return
        }
        const chunk = validEntries.slice(start, start + MAX_BATCH_UPLOAD_FILES)
        await uploadSingleChunk(sid, chunk, opEpoch)
      }
    },
    [ensureSession, isEpochCurrent, uploadSingleChunk],
  )

  const registerUploadedImage = useCallback(
    (file: File, image: ImageUploadResponse) => {
      queueSeqRef.current += 1
      const id = makeQueueId(queueSeqRef.current)
      const entry: UploadQueueItem = {
        id,
        file,
        fileName: file.name,
        sizeBytes: file.size,
        status: 'uploaded',
        image,
        error: null,
        warning: null,
        retryable: false,
        uploadedAt: new Date().toISOString(),
      }
      setUploadQueue((prev) => [...prev, entry])
    },
    [],
  )

  const retryUploadItem = useCallback(
    async (itemId: string): Promise<void> => {
      const target = uploadQueueRef.current.find((item) => item.id === itemId)
      if (!target || !target.retryable) {
        return
      }
      const opEpoch = epochRef.current
      let sid: string
      try {
        sid = await ensureSession()
      } catch (err: unknown) {
        if (!isEpochCurrent(opEpoch) || shouldSuppressError(err)) {
          return
        }
        const mapped = mapApiErrorToUserMessage(err)
        setError(mapped)
        setUploadQueue((prev) =>
          prev.map((item) =>
            item.id === itemId ? { ...item, error: mapped, retryable: mapped.retryable } : item,
          ),
        )
        return
      }
      if (!isEpochCurrent(opEpoch)) {
        return
      }
      sessionIdRef.current = sid
      await uploadSingleChunk(sid, [{ id: target.id, file: target.file }], opEpoch)
    },
    [ensureSession, isEpochCurrent, uploadSingleChunk],
  )

  const dismissUploadItem = useCallback((itemId: string) => {
    setUploadQueue((prev) => prev.filter((item) => item.id !== itemId))
  }, [])

  const clearCompletedUploads = useCallback(() => {
    setUploadQueue((prev) => prev.filter((item) => item.status !== 'uploaded'))
  }, [])

  // Adaptive polling for non-terminal batches (1s active, 2s queued/stalled, 429 Retry-After backoff <= 15s, tab-hidden pause/resume).
  const schedulePollingRef = useRef<() => void>(() => {})
  const runPollCycleRef = useRef<
    (loopToken: number, opEpoch: number) => Promise<void>
  >(() => Promise.resolve())

  const runPollCycle = useCallback(
    async (loopToken: number, opEpoch: number) => {
      if (!isEpochCurrent(opEpoch) || pollingLoopTokenRef.current !== loopToken) {
        return
      }
      const sid = sessionIdRef.current
      if (!sid) {
        setPollingState('idle')
        setPollingIntervalMs(null)
        return
      }
      if (typeof document !== 'undefined' && document.visibilityState === 'hidden') {
        setPollingState('paused_hidden')
        return
      }

      const activeId = activeBatchIdRef.current
      const nonTerminal = batchesRef.current.filter(
        (b) => !isTerminalBatchStatus(b.status),
      )
      if (nonTerminal.length === 0) {
        retryBackoffMsRef.current = 0
        setPollingBackoffSeconds(null)
        setPollingIntervalMs(null)
        setPollingState(batchesRef.current.length > 0 ? 'stopped' : 'idle')
        return
      }

      const target =
        nonTerminal.find((b) => b.batch_id === activeId) ?? nonTerminal[0]

      const controller = new AbortController()
      pollControllerRef.current?.abort()
      pollControllerRef.current = controller
      setPollingState(retryBackoffMsRef.current > 0 ? 'backoff' : 'polling')

      let nextDelayMs: number

      try {
        const snapshot = await getBatchStatusApi(
          sid,
          target.batch_id,
          controller.signal,
        )
        if (
          !isEpochCurrent(opEpoch) ||
          controller.signal.aborted ||
          pollingLoopTokenRef.current !== loopToken
        ) {
          return
        }

        retryBackoffMsRef.current = 0
        setPollingBackoffSeconds(null)
        setLastPollError(null)

        const sig = buildProgressSignature(snapshot)
        const now = Date.now()
        const prevMeta = lastSignatureRef.current[snapshot.batch_id]
        const changedAt =
          !prevMeta || prevMeta.sig !== sig ? now : prevMeta.changedAt
        lastSignatureRef.current[snapshot.batch_id] = { sig, changedAt }

        const updatedBatches = upsertBatch(batchesRef.current, snapshot)
        batchesMutationSeqRef.current += 1
        mutatedBatchesEpochRef.current = opEpoch
        batchesRef.current = updatedBatches
        setBatches(updatedBatches)

        const stillActive = updatedBatches.filter(
          (b) => !isTerminalBatchStatus(b.status),
        )

        if (isTerminalBatchStatus(snapshot.status) && snapshot.add_to_pages) {
          void refreshPages()
        }

        if (stillActive.length === 0) {
          setPollingState('stopped')
          setPollingIntervalMs(null)
          return
        }

        const stalled = now - changedAt >= POLL_STALL_THRESHOLD_MS
        const isQueued = snapshot.status === 'queued'
        nextDelayMs = isQueued || stalled ? POLL_SLOW_MS : POLL_FAST_MS
        setPollingState('polling')
        setPollingIntervalMs(nextDelayMs)
      } catch (err: unknown) {
        if (
          !isEpochCurrent(opEpoch) ||
          shouldSuppressError(err) ||
          pollingLoopTokenRef.current !== loopToken
        ) {
          return
        }

        if (isSessionGoneError(err)) {
          markSessionExpired(err)
          return
        }

        if (
          err instanceof ApiClientError &&
          err.status === 404 &&
          err.code === 'batch_not_found'
        ) {
          setLastPollError(mapApiErrorToUserMessage(err))
          const remaining = batchesRef.current.filter(
            (b) => b.batch_id !== target.batch_id,
          )
          batchesMutationSeqRef.current += 1
          mutatedBatchesEpochRef.current = opEpoch
          batchesRef.current = remaining
          setBatches(remaining)
          if (activeBatchIdRef.current === target.batch_id) {
            const nextId = remaining[0]?.batch_id ?? null
            activeBatchIdRef.current = nextId
            setActiveBatchIdState(nextId)
          }
          if (!remaining.some((b) => !isTerminalBatchStatus(b.status))) {
            setPollingState('stopped')
            setPollingIntervalMs(null)
            return
          }
          nextDelayMs = POLL_SLOW_MS
        } else if (err instanceof ApiClientError && err.status === 429) {
          const retryHeader = err.retryAfterSeconds
          const delayMs =
            retryHeader !== null && Number.isFinite(retryHeader)
              ? Math.min(
                  POLL_MAX_BACKOFF_MS,
                  Math.max(POLL_FAST_MS, Math.round(retryHeader * 1000)),
                )
              : retryBackoffMsRef.current > 0
                ? Math.min(POLL_MAX_BACKOFF_MS, retryBackoffMsRef.current * 2)
                : POLL_SLOW_MS
          retryBackoffMsRef.current = delayMs
          setLastPollError(mapApiErrorToUserMessage(err))
          setPollingState('backoff')
          setPollingBackoffSeconds(Math.ceil(delayMs / 1000))
          setPollingIntervalMs(delayMs)
          nextDelayMs = delayMs
        } else {
          const delayMs =
            retryBackoffMsRef.current > 0
              ? Math.min(POLL_MAX_BACKOFF_MS, retryBackoffMsRef.current * 2)
              : POLL_SLOW_MS
          retryBackoffMsRef.current = delayMs
          setLastPollError(mapApiErrorToUserMessage(err))
          setPollingState('backoff')
          setPollingBackoffSeconds(Math.ceil(delayMs / 1000))
          setPollingIntervalMs(delayMs)
          nextDelayMs = delayMs
        }
      } finally {
        if (pollControllerRef.current === controller) {
          pollControllerRef.current = null
        }
      }

      if (!isEpochCurrent(opEpoch) || pollingLoopTokenRef.current !== loopToken) {
        return
      }
      if (typeof document !== 'undefined' && document.visibilityState === 'hidden') {
        setPollingState('paused_hidden')
        return
      }
      clearPollTimer()
      pollTimerRef.current = setTimeout(() => {
        pollTimerRef.current = null
        void runPollCycleRef.current(loopToken, opEpoch)
      }, nextDelayMs)
    },
    [clearPollTimer, isEpochCurrent, markSessionExpired, refreshPages],
  )

  useEffect(() => {
    runPollCycleRef.current = runPollCycle
  }, [runPollCycle])

  const ensurePolling = useCallback(() => {
    const hasActive = batchesRef.current.some(
      (b) => !isTerminalBatchStatus(b.status),
    )
    if (!hasActive || !sessionIdRef.current) {
      return
    }
    if (typeof document !== 'undefined' && document.visibilityState === 'hidden') {
      setPollingState('paused_hidden')
      return
    }
    clearPollTimer()
    pollControllerRef.current?.abort()
    const loopToken = ++pollingLoopTokenRef.current
    const opEpoch = epochRef.current
    pollTimerRef.current = setTimeout(() => {
      pollTimerRef.current = null
      void runPollCycle(loopToken, opEpoch)
    }, POLL_FAST_MS)
    setPollingState('polling')
    setPollingIntervalMs(POLL_FAST_MS)
  }, [clearPollTimer, runPollCycle])

  useEffect(() => {
    schedulePollingRef.current = ensurePolling
  }, [ensurePolling])

  // Automatically hydrate existing pages and batches once per active session
  // (M1), guarding against duplicate effect runs, session switches, and races
  // against newer user mutations.
  useEffect(() => {
    if (
      !sessionId ||
      sessionStatus !== 'active' ||
      hydratedSessionRef.current === sessionId
    ) {
      return
    }
    hydratedSessionRef.current = sessionId
    const opEpoch = epochRef.current
    const pagesSeq = pagesMutationSeqRef.current
    const batchesSeq = batchesMutationSeqRef.current
    const controller = registerActionController()

    void (async () => {
      try {
        const [pagesResult, batchesResult] = await Promise.allSettled([
          getPagesApi(sessionId, controller.signal),
          listBatchesApi(sessionId, controller.signal),
        ])

        if (!isEpochCurrent(opEpoch) || controller.signal.aborted) {
          return
        }

        let sessionExpiredError: ApiClientError | null = null
        let firstError: unknown = null

        if (pagesResult.status === 'fulfilled') {
          if (
            mutatedPagesEpochRef.current !== opEpoch &&
            pagesMutationSeqRef.current === pagesSeq
          ) {
            lastCommittedPagesRef.current = pagesResult.value.pages
            pagesRef.current = pagesResult.value.pages
            setPages(pagesResult.value.pages)
          }
        } else if (!shouldSuppressError(pagesResult.reason)) {
          if (isSessionGoneError(pagesResult.reason)) {
            sessionExpiredError = pagesResult.reason
          } else {
            firstError = pagesResult.reason
          }
        }

        if (batchesResult.status === 'fulfilled') {
          if (
            mutatedBatchesEpochRef.current !== opEpoch &&
            batchesMutationSeqRef.current === batchesSeq
          ) {
            const loaded = batchesResult.value.batches
            batchesRef.current = loaded
            setBatches(loaded)
            if (
              loaded.length > 0 &&
              (!activeBatchIdRef.current ||
                !loaded.some((b) => b.batch_id === activeBatchIdRef.current))
            ) {
              const firstId = loaded[0].batch_id
              activeBatchIdRef.current = firstId
              setActiveBatchIdState(firstId)
            }
            if (loaded.some((b) => !isTerminalBatchStatus(b.status))) {
              schedulePollingRef.current()
            }
          }
        } else if (!shouldSuppressError(batchesResult.reason)) {
          if (isSessionGoneError(batchesResult.reason)) {
            sessionExpiredError = sessionExpiredError ?? batchesResult.reason
          } else {
            firstError = firstError ?? batchesResult.reason
          }
        }

        if (sessionExpiredError) {
          markSessionExpired(sessionExpiredError)
          return
        }
        if (firstError !== null) {
          setError(mapApiErrorToUserMessage(firstError))
        }
      } finally {
        releaseActionController(controller)
      }
    })()
  }, [
    sessionId,
    sessionStatus,
    isEpochCurrent,
    markSessionExpired,
    registerActionController,
    releaseActionController,
  ])

  // Pause polling when tab is hidden; resume when visible again.
  useEffect(() => {
    if (typeof document === 'undefined') {
      return
    }
    const handleVisibilityChange = () => {
      const hasActive = batchesRef.current.some(
        (b) => !isTerminalBatchStatus(b.status),
      )
      if (!hasActive || !sessionIdRef.current) {
        return
      }
      if (document.visibilityState === 'hidden') {
        clearPollTimer()
        pollControllerRef.current?.abort()
        pollControllerRef.current = null
        pollingLoopTokenRef.current += 1
        setPollingState('paused_hidden')
      } else {
        schedulePollingRef.current()
      }
    }
    document.addEventListener('visibilitychange', handleVisibilityChange)
    return () => {
      document.removeEventListener('visibilitychange', handleVisibilityChange)
    }
  }, [clearPollTimer])

  const submitBatch = useCallback(
    async (
      options: SubmitBatchOptions,
    ): Promise<BatchStatusResponse | null> => {
      if (options.imageIds.length === 0) {
        return null
      }
      const opEpoch = epochRef.current
      setIsSubmittingBatch(true)
      setError(null)
      const controller = registerActionController()
      try {
        const sid = await ensureSession()
        if (!isEpochCurrent(opEpoch) || controller.signal.aborted) {
          return null
        }
        // Sync ref immediately so polling and subsequent actions see the newly
        // created session before SessionContext's state effect flushes.
        sessionIdRef.current = sid

        const payload: BatchCreateRequest = {
          image_ids: options.imageIds,
          scan_config: options.scanConfig,
          enhance_config: options.enhanceConfig ?? null,
          add_to_pages: options.addToPages ?? true,
          preset_name: options.presetName ?? null,
        }
        const created = await createBatchApi(sid, payload, controller.signal)
        if (!isEpochCurrent(opEpoch) || controller.signal.aborted) {
          return null
        }

        const snapshot = await getBatchStatusApi(
          sid,
          created.batch_id,
          controller.signal,
        )
        if (!isEpochCurrent(opEpoch) || controller.signal.aborted) {
          return null
        }

        retryBackoffMsRef.current = 0
        setPollingBackoffSeconds(null)
        setLastPollError(null)
        lastSignatureRef.current[snapshot.batch_id] = {
          sig: buildProgressSignature(snapshot),
          changedAt: Date.now(),
        }
        const nextBatches = upsertBatch(batchesRef.current, snapshot)
        batchesMutationSeqRef.current += 1
        mutatedBatchesEpochRef.current = opEpoch
        batchesRef.current = nextBatches
        setBatches(nextBatches)
        activeBatchIdRef.current = snapshot.batch_id
        setActiveBatchIdState(snapshot.batch_id)

        if (!isTerminalBatchStatus(snapshot.status)) {
          ensurePolling()
        } else {
          setPollingState('stopped')
          setPollingIntervalMs(null)
        }
        return snapshot
      } catch (err: unknown) {
        if (!isEpochCurrent(opEpoch) || shouldSuppressError(err)) {
          return null
        }
        if (isSessionGoneError(err)) {
          markSessionExpired(err)
          return null
        }
        const mapped = mapApiErrorToUserMessage(err)
        setError(mapped)
        return null
      } finally {
        releaseActionController(controller)
        if (isEpochCurrent(opEpoch)) {
          setIsSubmittingBatch(false)
        }
      }
    },
    [
      ensurePolling,
      ensureSession,
      isEpochCurrent,
      markSessionExpired,
      registerActionController,
      releaseActionController,
    ],
  )

  const cancelBatch = useCallback(
    async (batchId: string): Promise<boolean> => {
      const sid = sessionIdRef.current
      if (!sid) {
        return false
      }
      const opEpoch = epochRef.current
      const controller = registerActionController()
      setError(null)
      try {
        await cancelBatchApi(sid, batchId, controller.signal)
        if (!isEpochCurrent(opEpoch) || controller.signal.aborted) {
          return false
        }
        const snapshot = await getBatchStatusApi(sid, batchId, controller.signal)
        if (!isEpochCurrent(opEpoch) || controller.signal.aborted) {
          return false
        }
        const nextBatches = upsertBatch(batchesRef.current, snapshot)
        batchesMutationSeqRef.current += 1
        mutatedBatchesEpochRef.current = opEpoch
        batchesRef.current = nextBatches
        setBatches(nextBatches)
        if (!isTerminalBatchStatus(snapshot.status)) {
          ensurePolling()
        } else if (!nextBatches.some((b) => !isTerminalBatchStatus(b.status))) {
          clearPollTimer()
          pollingLoopTokenRef.current += 1
          setPollingState('stopped')
          setPollingIntervalMs(null)
        }
        return true
      } catch (err: unknown) {
        if (!isEpochCurrent(opEpoch) || shouldSuppressError(err)) {
          return false
        }
        if (isSessionGoneError(err)) {
          markSessionExpired(err)
          return false
        }
        const mapped = mapApiErrorToUserMessage(err)
        setError(mapped)
        return false
      } finally {
        releaseActionController(controller)
      }
    },
    [
      clearPollTimer,
      ensurePolling,
      isEpochCurrent,
      markSessionExpired,
      registerActionController,
      releaseActionController,
    ],
  )

  const retryBatch = useCallback(
    async (
      batchId: string,
      imageIds?: string[],
    ): Promise<BatchStatusResponse | null> => {
      const sid = sessionIdRef.current
      if (!sid) {
        return null
      }
      const opEpoch = epochRef.current
      setIsSubmittingBatch(true)
      setError(null)
      const controller = registerActionController()
      try {
        const created = await retryBatchApi(
          sid,
          batchId,
          imageIds && imageIds.length > 0 ? { image_ids: imageIds } : undefined,
          controller.signal,
        )
        if (!isEpochCurrent(opEpoch) || controller.signal.aborted) {
          return null
        }
        const snapshot = await getBatchStatusApi(
          sid,
          created.batch_id,
          controller.signal,
        )
        if (!isEpochCurrent(opEpoch) || controller.signal.aborted) {
          return null
        }
        retryBackoffMsRef.current = 0
        setPollingBackoffSeconds(null)
        setLastPollError(null)
        lastSignatureRef.current[snapshot.batch_id] = {
          sig: buildProgressSignature(snapshot),
          changedAt: Date.now(),
        }
        const nextBatches = upsertBatch(batchesRef.current, snapshot)
        batchesMutationSeqRef.current += 1
        mutatedBatchesEpochRef.current = opEpoch
        batchesRef.current = nextBatches
        setBatches(nextBatches)
        activeBatchIdRef.current = snapshot.batch_id
        setActiveBatchIdState(snapshot.batch_id)
        if (!isTerminalBatchStatus(snapshot.status)) {
          ensurePolling()
        }
        return snapshot
      } catch (err: unknown) {
        if (!isEpochCurrent(opEpoch) || shouldSuppressError(err)) {
          return null
        }
        if (isSessionGoneError(err)) {
          markSessionExpired(err)
          return null
        }
        const mapped = mapApiErrorToUserMessage(err)
        setError(mapped)
        return null
      } finally {
        releaseActionController(controller)
        if (isEpochCurrent(opEpoch)) {
          setIsSubmittingBatch(false)
        }
      }
    },
    [
      ensurePolling,
      isEpochCurrent,
      markSessionExpired,
      registerActionController,
      releaseActionController,
    ],
  )

  const addUploadedImagesToPages = useCallback(
    async (imageIds: string[]): Promise<boolean> => {
      const sid = sessionIdRef.current
      if (!sid || imageIds.length === 0) {
        return false
      }
      const opEpoch = epochRef.current
      const seq = ++pagesMutationSeqRef.current
      const controller = registerActionController()
      setError(null)
      return enqueuePageOp(async () => {
        try {
          if (!isEpochCurrent(opEpoch) || controller.signal.aborted) {
            return false
          }
          const res = await updatePagesApi(
            sid,
            { action: 'add', image_ids: imageIds },
            controller.signal,
          )
          if (!isEpochCurrent(opEpoch) || controller.signal.aborted) {
            return false
          }
          lastCommittedPagesRef.current = res.pages
          mutatedPagesEpochRef.current = opEpoch
          if (pagesMutationSeqRef.current !== seq) {
            return false
          }
          pagesRef.current = res.pages
          setPages(res.pages)
          notify({
            tone: 'success',
            title: 'Added to Pages',
            message: `Document stack now has ${res.total_pages} page(s).`,
            dedupeKey: 'pages-added',
          })
          return true
        } catch (err: unknown) {
          if (!isEpochCurrent(opEpoch) || shouldSuppressError(err)) {
            return false
          }
          if (isSessionGoneError(err)) {
            markSessionExpired(err)
            return false
          }
          setError(mapApiErrorToUserMessage(err))
          return false
        } finally {
          releaseActionController(controller)
        }
      })
    },
    [
      enqueuePageOp,
      isEpochCurrent,
      markSessionExpired,
      notify,
      registerActionController,
      releaseActionController,
    ],
  )

  const insertPages = useCallback(
    async (
      imageIds: string[],
      insertIndex: number | null = null,
    ): Promise<boolean> => {
      const sid = sessionIdRef.current
      if (!sid || imageIds.length === 0) {
        return false
      }
      const opEpoch = epochRef.current
      const seq = ++pagesMutationSeqRef.current
      const controller = registerActionController()
      setError(null)
      return enqueuePageOp(async () => {
        try {
          if (!isEpochCurrent(opEpoch) || controller.signal.aborted) {
            return false
          }
          const res = await updatePagesApi(
            sid,
            { action: 'add', image_ids: imageIds, insert_index: insertIndex },
            controller.signal,
          )
          if (!isEpochCurrent(opEpoch) || controller.signal.aborted) {
            return false
          }
          lastCommittedPagesRef.current = res.pages
          mutatedPagesEpochRef.current = opEpoch
          if (pagesMutationSeqRef.current !== seq) {
            return false
          }
          pagesRef.current = res.pages
          setPages(res.pages)
          notify({
            tone: 'success',
            title: 'Pages Updated',
            message: `Document stack now has ${res.total_pages} page(s).`,
            dedupeKey: 'pages-inserted',
          })
          return true
        } catch (err: unknown) {
          if (!isEpochCurrent(opEpoch) || shouldSuppressError(err)) {
            return false
          }
          if (isSessionGoneError(err)) {
            markSessionExpired(err)
            return false
          }
          setError(mapApiErrorToUserMessage(err))
          return false
        } finally {
          releaseActionController(controller)
        }
      })
    },
    [
      enqueuePageOp,
      isEpochCurrent,
      markSessionExpired,
      notify,
      registerActionController,
      releaseActionController,
    ],
  )

  const reorderPages = useCallback(
    async (pageOrder: string[]): Promise<boolean> => {
      const sid = sessionIdRef.current
      if (!sid || pageOrder.length === 0) {
        return false
      }
      const previous = pagesRef.current
      const byId = new Map(previous.map((p) => [p.page_id, p]))
      if (
        pageOrder.length !== previous.length ||
        new Set(pageOrder).size !== previous.length ||
        pageOrder.some((id) => !byId.has(id))
      ) {
        return false
      }

      const optimistic = pageOrder.map((id, idx) => ({
        ...byId.get(id)!,
        order_index: idx,
      }))
      const opEpoch = epochRef.current
      const seq = ++pagesMutationSeqRef.current
      mutatedPagesEpochRef.current = opEpoch
      pagesRef.current = optimistic
      setPages(optimistic)
      setError(null)

      const controller = registerActionController()
      return enqueuePageOp(async () => {
        try {
          if (!isEpochCurrent(opEpoch) || controller.signal.aborted) {
            return false
          }
          const res = await updatePagesApi(
            sid,
            { action: 'reorder', page_order: pageOrder },
            controller.signal,
          )
          if (!isEpochCurrent(opEpoch) || controller.signal.aborted) {
            return false
          }
          lastCommittedPagesRef.current = res.pages
          if (pagesMutationSeqRef.current !== seq) {
            return false
          }
          pagesRef.current = res.pages
          setPages(res.pages)
          return true
        } catch (err: unknown) {
          if (!isEpochCurrent(opEpoch) || shouldSuppressError(err)) {
            return false
          }
          if (isSessionGoneError(err)) {
            markSessionExpired(err)
            return false
          }
          if (pagesMutationSeqRef.current === seq) {
            pagesRef.current = lastCommittedPagesRef.current
            setPages(lastCommittedPagesRef.current)
          }
          setError(mapApiErrorToUserMessage(err))
          return false
        } finally {
          releaseActionController(controller)
        }
      })
    },
    [
      enqueuePageOp,
      isEpochCurrent,
      markSessionExpired,
      registerActionController,
      releaseActionController,
    ],
  )

  const removePages = useCallback(
    async (pageIds: string[]): Promise<boolean> => {
      const sid = sessionIdRef.current
      if (!sid || pageIds.length === 0) {
        return false
      }
      const removeSet = new Set(pageIds)
      const previous = pagesRef.current
      const removed = previous
        .map((p, idx) => ({ page: p, insertIndex: idx }))
        .filter((entry) => removeSet.has(entry.page.page_id))
      if (removed.length === 0) {
        return false
      }

      const undoSnapshot: RemovedPagesSnapshot = {
        pages: removed.map((entry) => entry.page),
        restoreEntries: removed.map((entry) => ({
          imageId: entry.page.image_id,
          insertIndex: entry.insertIndex,
        })),
      }
      const optimistic = previous
        .filter((p) => !removeSet.has(p.page_id))
        .map((p, idx) => ({ ...p, order_index: idx }))

      const opEpoch = epochRef.current
      const seq = ++pagesMutationSeqRef.current
      mutatedPagesEpochRef.current = opEpoch
      pagesRef.current = optimistic
      setPages(optimistic)
      setSelectedPageIds((prev) => prev.filter((id) => !removeSet.has(id)))
      setError(null)

      const controller = registerActionController()
      pendingRemoveCountRef.current += 1
      return enqueuePageOp(async () => {
        try {
          if (!isEpochCurrent(opEpoch) || controller.signal.aborted) {
            return false
          }
          const res = await updatePagesApi(
            sid,
            { action: 'remove', page_ids: pageIds },
            controller.signal,
          )
          if (!isEpochCurrent(opEpoch) || controller.signal.aborted) {
            return false
          }
          lastCommittedPagesRef.current = res.pages
          lastRemovedPagesRef.current = undoSnapshot
          setLastRemovedPages(undoSnapshot)
          if (pagesMutationSeqRef.current !== seq) {
            return false
          }
          pagesRef.current = res.pages
          setPages(res.pages)
          return true
        } catch (err: unknown) {
          if (!isEpochCurrent(opEpoch) || shouldSuppressError(err)) {
            return false
          }
          if (isSessionGoneError(err)) {
            markSessionExpired(err)
            return false
          }
          if (pagesMutationSeqRef.current === seq) {
            pagesRef.current = lastCommittedPagesRef.current
            setPages(lastCommittedPagesRef.current)
          }
          setError(mapApiErrorToUserMessage(err))
          return false
        } finally {
          if (isEpochCurrent(opEpoch)) {
            pendingRemoveCountRef.current = Math.max(
              0,
              pendingRemoveCountRef.current - 1,
            )
          }
          releaseActionController(controller)
        }
      })
    },
    [
      enqueuePageOp,
      isEpochCurrent,
      markSessionExpired,
      registerActionController,
      releaseActionController,
    ],
  )

  const undoRemovePages = useCallback(async (): Promise<boolean> => {
    const sid = sessionIdRef.current
    if (
      !sid ||
      (!lastRemovedPagesRef.current && pendingRemoveCountRef.current === 0)
    ) {
      return false
    }
    const opEpoch = epochRef.current
    const seq = ++pagesMutationSeqRef.current
    const controller = registerActionController()
    setError(null)
    return enqueuePageOp(async () => {
      try {
        if (!isEpochCurrent(opEpoch) || controller.signal.aborted) {
          return false
        }
        const snapshot = lastRemovedPagesRef.current
        if (!snapshot || snapshot.restoreEntries.length === 0) {
          return false
        }
        const sorted = [...snapshot.restoreEntries].sort(
          (a, b) => a.insertIndex - b.insertIndex,
        )
        let remainingEntries = sorted
        let remainingPages = snapshot.pages
        let restoredCount = 0

        for (const entry of sorted) {
          if (!isEpochCurrent(opEpoch) || controller.signal.aborted) {
            return false
          }
          const clampedIdx = Math.max(
            0,
            Math.min(entry.insertIndex, lastCommittedPagesRef.current.length),
          )
          const res = await updatePagesApi(
            sid,
            {
              action: 'add',
              image_ids: [entry.imageId],
              insert_index: clampedIdx,
            },
            controller.signal,
          )
          if (!isEpochCurrent(opEpoch) || controller.signal.aborted) {
            return false
          }

          restoredCount += 1
          lastCommittedPagesRef.current = res.pages
          mutatedPagesEpochRef.current = opEpoch
          remainingEntries = remainingEntries.filter(
            (item) => item.imageId !== entry.imageId,
          )
          remainingPages = remainingPages.filter(
            (page) => page.image_id !== entry.imageId,
          )
          const nextSnapshot: RemovedPagesSnapshot | null =
            remainingEntries.length > 0
              ? { pages: remainingPages, restoreEntries: remainingEntries }
              : null
          lastRemovedPagesRef.current = nextSnapshot
          setLastRemovedPages(nextSnapshot)

          // If a newer mutation was queued while this add was in flight,
          // keep lastCommittedPagesRef and remaining undo entries aligned
          // with the server response and yield the queue slot without
          // overwriting the queued mutation's optimistic UI or sequence.
          if (pagesMutationSeqRef.current !== seq) {
            return false
          }
          pagesRef.current = res.pages
          setPages(res.pages)
        }

        notify({
          tone: 'success',
          title: 'Pages Restored',
          message: `Restored ${restoredCount} removed page(s).`,
          dedupeKey: 'pages-undo-remove',
        })
        return true
      } catch (err: unknown) {
        if (!isEpochCurrent(opEpoch) || shouldSuppressError(err)) {
          return false
        }
        if (isSessionGoneError(err)) {
          markSessionExpired(err)
          return false
        }
        setError(mapApiErrorToUserMessage(err))
        return false
      } finally {
        releaseActionController(controller)
      }
    })
  }, [
    enqueuePageOp,
    isEpochCurrent,
    markSessionExpired,
    notify,
    registerActionController,
    releaseActionController,
  ])

  const replacePage = useCallback(
    async (
      pageId: string,
      imageId: string,
      preserveRotation = false,
    ): Promise<boolean> => {
      const sid = sessionIdRef.current
      if (!sid) {
        return false
      }
      const opEpoch = epochRef.current
      const seq = ++pagesMutationSeqRef.current
      const controller = registerActionController()
      setError(null)
      return enqueuePageOp(async () => {
        try {
          if (!isEpochCurrent(opEpoch) || controller.signal.aborted) {
            return false
          }
          const res = await updatePagesApi(
            sid,
            {
              action: 'replace',
              page_id: pageId,
              image_id: imageId,
              preserve_rotation: preserveRotation,
            },
            controller.signal,
          )
          if (!isEpochCurrent(opEpoch) || controller.signal.aborted) {
            return false
          }
          lastCommittedPagesRef.current = res.pages
          mutatedPagesEpochRef.current = opEpoch
          if (pagesMutationSeqRef.current !== seq) {
            return false
          }
          pagesRef.current = res.pages
          setPages(res.pages)
          notify({
            tone: 'success',
            title: 'Page Replaced',
            message: 'Page updated in place without changing stack order.',
            dedupeKey: 'page-replaced',
          })
          return true
        } catch (err: unknown) {
          if (!isEpochCurrent(opEpoch) || shouldSuppressError(err)) {
            return false
          }
          if (isSessionGoneError(err)) {
            markSessionExpired(err)
            return false
          }
          setError(mapApiErrorToUserMessage(err))
          return false
        } finally {
          releaseActionController(controller)
        }
      })
    },
    [
      enqueuePageOp,
      isEpochCurrent,
      markSessionExpired,
      notify,
      registerActionController,
      releaseActionController,
    ],
  )

  const rotatePages = useCallback(
    async (pageIds: string[], deltaDeg: number): Promise<boolean> => {
      const sid = sessionIdRef.current
      if (!sid || pageIds.length === 0) {
        return false
      }
      const targetSet = new Set(pageIds)
      const previous = pagesRef.current
      const optimistic = previous.map((p) => {
        if (!targetSet.has(p.page_id)) {
          return p
        }
        const nextRot = ((((p.rotation_deg + deltaDeg) % 360) + 360) %
          360) as PageRotation
        return { ...p, rotation_deg: nextRot }
      })

      const opEpoch = epochRef.current
      const seq = ++pagesMutationSeqRef.current
      mutatedPagesEpochRef.current = opEpoch
      pagesRef.current = optimistic
      setPages(optimistic)
      setError(null)

      const controller = registerActionController()
      return enqueuePageOp(async () => {
        try {
          if (!isEpochCurrent(opEpoch) || controller.signal.aborted) {
            return false
          }
          const res = await updatePagesApi(
            sid,
            { action: 'rotate', page_ids: pageIds, delta_deg: deltaDeg },
            controller.signal,
          )
          if (!isEpochCurrent(opEpoch) || controller.signal.aborted) {
            return false
          }
          lastCommittedPagesRef.current = res.pages
          if (pagesMutationSeqRef.current !== seq) {
            return false
          }
          pagesRef.current = res.pages
          setPages(res.pages)
          return true
        } catch (err: unknown) {
          if (!isEpochCurrent(opEpoch) || shouldSuppressError(err)) {
            return false
          }
          if (isSessionGoneError(err)) {
            markSessionExpired(err)
            return false
          }
          if (pagesMutationSeqRef.current === seq) {
            pagesRef.current = lastCommittedPagesRef.current
            setPages(lastCommittedPagesRef.current)
          }
          setError(mapApiErrorToUserMessage(err))
          return false
        } finally {
          releaseActionController(controller)
        }
      })
    },
    [
      enqueuePageOp,
      isEpochCurrent,
      markSessionExpired,
      registerActionController,
      releaseActionController,
    ],
  )

  const setActiveBatchId = useCallback((batchId: string | null) => {
    activeBatchIdRef.current = batchId
    setActiveBatchIdState(batchId)
  }, [])

  const clearError = useCallback(() => {
    setError(null)
  }, [])

  const activeBatch = useMemo(() => {
    if (!activeBatchId) {
      return batches[0] ?? null
    }
    return batches.find((b) => b.batch_id === activeBatchId) ?? batches[0] ?? null
  }, [activeBatchId, batches])

  const value = useMemo<MultiPageContextValue>(
    () => ({
      pages,
      batches,
      activeBatch,
      uploadQueue,
      selectedPageIds,
      pendingEditImageId,
      lastRemovedPages,
      isLoadingPages,
      isSubmittingBatch,
      isSessionClosing: sessionStatus === 'closing',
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
      refreshPages,
      refreshBatches,
      addUploadedImagesToPages,
      insertPages,
      reorderPages,
      removePages,
      undoRemovePages,
      replacePage,
      rotatePages,
      setActiveBatchId,
      setSelectedPageIds,
      setPendingEditImageId,
      clearError,
    }),
    [
      pages,
      batches,
      activeBatch,
      uploadQueue,
      selectedPageIds,
      pendingEditImageId,
      lastRemovedPages,
      isLoadingPages,
      isSubmittingBatch,
      sessionStatus,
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
      refreshPages,
      refreshBatches,
      addUploadedImagesToPages,
      insertPages,
      reorderPages,
      removePages,
      undoRemovePages,
      replacePage,
      rotatePages,
      setActiveBatchId,
      clearError,
    ],
  )

  return (
    <MultiPageContext.Provider value={value}>
      {children}
    </MultiPageContext.Provider>
  )
}

// eslint-disable-next-line react-refresh/only-export-components
export function useOptionalMultiPage(): MultiPageContextValue | null {
  return useContext(MultiPageContext)
}

// eslint-disable-next-line react-refresh/only-export-components
export function useMultiPage(): MultiPageContextValue {
  const context = useContext(MultiPageContext)
  if (!context) {
    throw new Error('useMultiPage must be used within a MultiPageProvider.')
  }
  return context
}
