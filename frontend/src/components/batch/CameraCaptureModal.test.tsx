import { cleanup, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import CameraCaptureModal from './CameraCaptureModal'

vi.mock('../../services/api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../services/api')>()
  return {
    ...actual,
    uploadImage: vi.fn(),
  }
})

import { uploadImage } from '../../services/api'

function makeStream(deviceId = 'cam-1') {
  const stop = vi.fn()
  const track = {
    stop,
    getSettings: () => ({ deviceId }),
  } as unknown as MediaStreamTrack
  const stream = {
    getTracks: () => [track],
    getVideoTracks: () => [track],
  } as unknown as MediaStream
  return { stream, stop }
}

describe('CameraCaptureModal', () => {
  const origIsSecureContext = window.isSecureContext
  const origMediaDevices = navigator.mediaDevices
  const origGetContext = HTMLCanvasElement.prototype.getContext
  const origToBlob = HTMLCanvasElement.prototype.toBlob

  beforeEach(() => {
    vi.clearAllMocks()
    localStorage.clear()
    Object.defineProperty(window, 'isSecureContext', {
      configurable: true,
      value: true,
    })
  })

  afterEach(() => {
    cleanup()
    Object.defineProperty(window, 'isSecureContext', {
      configurable: true,
      value: origIsSecureContext,
    })
    Object.defineProperty(navigator, 'mediaDevices', {
      configurable: true,
      value: origMediaDevices,
    })
    HTMLCanvasElement.prototype.getContext = origGetContext
    HTMLCanvasElement.prototype.toBlob = origToBlob
  })

  it('captures frame, uploads via single-image API, closes, and stops tracks', async () => {
    const user = userEvent.setup()
    const mock = makeStream('cam-back')
    Object.defineProperty(navigator, 'mediaDevices', {
      configurable: true,
      value: {
        getUserMedia: vi.fn().mockResolvedValue(mock.stream),
        enumerateDevices: vi.fn().mockResolvedValue([
          { kind: 'videoinput', deviceId: 'cam-back', label: 'Rear Camera' },
        ]),
      },
    })
    HTMLCanvasElement.prototype.getContext = vi
      .fn()
      .mockReturnValue({ drawImage: vi.fn() }) as unknown as typeof origGetContext
    HTMLCanvasElement.prototype.toBlob = vi.fn((cb: BlobCallback) => {
      cb(new Blob(['jpegbytes'], { type: 'image/jpeg' }))
    })
    vi.mocked(uploadImage).mockResolvedValue({
      image_id: 'cap-img-1',
      width: 640,
      height: 480,
      format: 'JPEG',
      preview_url: '/api/v1/sessions/sess-1/images/cap-img-1',
    })

    const onClose = vi.fn()
    const onCapturedUploaded = vi.fn()

    render(
      <CameraCaptureModal
        open
        ensureSession={() => Promise.resolve('sess-1')}
        onClose={onClose}
        onCapturedUploaded={onCapturedUploaded}
      />,
    )

    const video = screen.getByLabelText('Live camera preview')
    Object.defineProperty(video, 'videoWidth', { configurable: true, value: 640 })
    Object.defineProperty(video, 'videoHeight', { configurable: true, value: 480 })

    const captureBtn = await screen.findByRole('button', {
      name: 'Capture photo',
    })
    await waitFor(() => expect(captureBtn).not.toBeDisabled())
    await user.click(captureBtn)

    await waitFor(() => expect(onCapturedUploaded).toHaveBeenCalledTimes(1))
    expect(uploadImage).toHaveBeenCalledWith(
      'sess-1',
      expect.any(File),
      expect.any(AbortSignal),
    )
    expect(onClose).toHaveBeenCalledTimes(1)
    expect(mock.stop).toHaveBeenCalled()
    expect(localStorage.length).toBe(0)
  })

  it('shows fallback error directing user to file upload when permission is denied', async () => {
    const user = userEvent.setup()
    Object.defineProperty(navigator, 'mediaDevices', {
      configurable: true,
      value: {
        getUserMedia: vi
          .fn()
          .mockRejectedValue(new DOMException('denied', 'NotAllowedError')),
        enumerateDevices: vi.fn(),
      },
    })
    const onClose = vi.fn()

    render(
      <CameraCaptureModal
        open
        ensureSession={() => Promise.resolve('sess-1')}
        onClose={onClose}
        onCapturedUploaded={vi.fn()}
      />,
    )

    expect(
      await screen.findByText('Camera Permission Denied'),
    ).toBeInTheDocument()
    await user.click(
      screen.getByRole('button', { name: 'Use file upload instead' }),
    )
    expect(onClose).toHaveBeenCalledTimes(1)
  })

  it('stops camera tracks when closed with Escape key', async () => {
    const user = userEvent.setup()
    const mock = makeStream('cam-esc')
    Object.defineProperty(navigator, 'mediaDevices', {
      configurable: true,
      value: {
        getUserMedia: vi.fn().mockResolvedValue(mock.stream),
        enumerateDevices: vi.fn().mockResolvedValue([]),
      },
    })
    const onClose = vi.fn()

    render(
      <CameraCaptureModal
        open
        ensureSession={() => Promise.resolve('sess-1')}
        onClose={onClose}
        onCapturedUploaded={vi.fn()}
      />,
    )

    await waitFor(() =>
      expect(screen.getByRole('button', { name: 'Capture photo' })).not.toBeDisabled(),
    )
    await user.keyboard('{Escape}')
    expect(onClose).toHaveBeenCalledTimes(1)
    expect(mock.stop).toHaveBeenCalled()
  })

  it('prevents upload and stops tracks when closed while canvas.toBlob is pending (M2)', async () => {
    const user = userEvent.setup()
    const mock = makeStream('cam-blob-close')
    let pendingBlobCb: BlobCallback | null = null
    Object.defineProperty(navigator, 'mediaDevices', {
      configurable: true,
      value: {
        getUserMedia: vi.fn().mockResolvedValue(mock.stream),
        enumerateDevices: vi.fn().mockResolvedValue([]),
      },
    })
    HTMLCanvasElement.prototype.getContext = vi
      .fn()
      .mockReturnValue({ drawImage: vi.fn() }) as unknown as typeof origGetContext
    HTMLCanvasElement.prototype.toBlob = vi.fn((cb: BlobCallback) => {
      pendingBlobCb = cb
    })

    const ensureSession = vi.fn(() => Promise.resolve('sess-1'))
    const onClose = vi.fn()
    const onCapturedUploaded = vi.fn()

    render(
      <CameraCaptureModal
        open
        ensureSession={ensureSession}
        onClose={onClose}
        onCapturedUploaded={onCapturedUploaded}
      />,
    )

    const video = screen.getByLabelText('Live camera preview')
    Object.defineProperty(video, 'videoWidth', { configurable: true, value: 640 })
    Object.defineProperty(video, 'videoHeight', { configurable: true, value: 480 })

    const captureBtn = await screen.findByRole('button', {
      name: 'Capture photo',
    })
    await waitFor(() => expect(captureBtn).not.toBeDisabled())
    await user.click(captureBtn)
    expect(pendingBlobCb).not.toBeNull()

    // Cancel/close while toBlob is still pending.
    await user.click(screen.getByRole('button', { name: 'Cancel' }))
    expect(onClose).toHaveBeenCalledTimes(1)
    expect(mock.stop).toHaveBeenCalled()

    // Late toBlob callback must NEVER trigger ensureSession or uploadImage.
    pendingBlobCb?.(new Blob(['stale-jpeg'], { type: 'image/jpeg' }))
    await Promise.resolve()
    await Promise.resolve()

    expect(ensureSession).not.toHaveBeenCalled()
    expect(uploadImage).not.toHaveBeenCalled()
    expect(onCapturedUploaded).not.toHaveBeenCalled()
  })

  it('prevents upload when unmounted while canvas.toBlob is pending (M2)', async () => {
    const user = userEvent.setup()
    const mock = makeStream('cam-blob-unmount')
    let pendingBlobCb: BlobCallback | null = null
    Object.defineProperty(navigator, 'mediaDevices', {
      configurable: true,
      value: {
        getUserMedia: vi.fn().mockResolvedValue(mock.stream),
        enumerateDevices: vi.fn().mockResolvedValue([]),
      },
    })
    HTMLCanvasElement.prototype.getContext = vi
      .fn()
      .mockReturnValue({ drawImage: vi.fn() }) as unknown as typeof origGetContext
    HTMLCanvasElement.prototype.toBlob = vi.fn((cb: BlobCallback) => {
      pendingBlobCb = cb
    })

    const ensureSession = vi.fn(() => Promise.resolve('sess-1'))
    const onCapturedUploaded = vi.fn()
    const { unmount } = render(
      <CameraCaptureModal
        open
        ensureSession={ensureSession}
        onClose={vi.fn()}
        onCapturedUploaded={onCapturedUploaded}
      />,
    )

    const video = screen.getByLabelText('Live camera preview')
    Object.defineProperty(video, 'videoWidth', { configurable: true, value: 640 })
    Object.defineProperty(video, 'videoHeight', { configurable: true, value: 480 })

    const captureBtn = await screen.findByRole('button', {
      name: 'Capture photo',
    })
    await waitFor(() => expect(captureBtn).not.toBeDisabled())
    await user.click(captureBtn)
    expect(pendingBlobCb).not.toBeNull()

    unmount()
    expect(mock.stop).toHaveBeenCalled()

    pendingBlobCb?.(new Blob(['unmounted-jpeg'], { type: 'image/jpeg' }))
    await Promise.resolve()
    await Promise.resolve()

    expect(ensureSession).not.toHaveBeenCalled()
    expect(uploadImage).not.toHaveBeenCalled()
    expect(onCapturedUploaded).not.toHaveBeenCalled()
  })

  it('aborts active upload when closed mid-upload (M2)', async () => {
    const user = userEvent.setup()
    const mock = makeStream('cam-abort-upload')
    let capturedSignal: AbortSignal | undefined
    let resolveUpload: ((res: {
      image_id: string
      width: number
      height: number
      format: string
      preview_url: string
    }) => void) | null = null

    Object.defineProperty(navigator, 'mediaDevices', {
      configurable: true,
      value: {
        getUserMedia: vi.fn().mockResolvedValue(mock.stream),
        enumerateDevices: vi.fn().mockResolvedValue([]),
      },
    })
    HTMLCanvasElement.prototype.getContext = vi
      .fn()
      .mockReturnValue({ drawImage: vi.fn() }) as unknown as typeof origGetContext
    HTMLCanvasElement.prototype.toBlob = vi.fn((cb: BlobCallback) => {
      cb(new Blob(['jpegbytes'], { type: 'image/jpeg' }))
    })
    vi.mocked(uploadImage).mockImplementationOnce((_sid, _file, signal) => {
      capturedSignal = signal
      return new Promise((resolve) => {
        resolveUpload = resolve
      })
    })

    const onClose = vi.fn()
    const onCapturedUploaded = vi.fn()
    render(
      <CameraCaptureModal
        open
        ensureSession={() => Promise.resolve('sess-1')}
        onClose={onClose}
        onCapturedUploaded={onCapturedUploaded}
      />,
    )

    const video = screen.getByLabelText('Live camera preview')
    Object.defineProperty(video, 'videoWidth', { configurable: true, value: 640 })
    Object.defineProperty(video, 'videoHeight', { configurable: true, value: 480 })

    const captureBtn = await screen.findByRole('button', {
      name: 'Capture photo',
    })
    await waitFor(() => expect(captureBtn).not.toBeDisabled())
    await user.click(captureBtn)

    await waitFor(() => expect(uploadImage).toHaveBeenCalledTimes(1))
    expect(capturedSignal?.aborted).toBe(false)

    await user.click(screen.getByRole('button', { name: 'Close camera capture' }))
    expect(capturedSignal?.aborted).toBe(true)
    expect(onClose).toHaveBeenCalledTimes(1)
    expect(mock.stop).toHaveBeenCalled()

    resolveUpload?.({
      image_id: 'stale-cap',
      width: 640,
      height: 480,
      format: 'JPEG',
      preview_url: '/stale',
    })
    await Promise.resolve()
    await Promise.resolve()
    expect(onCapturedUploaded).not.toHaveBeenCalled()
  })

  it('ignores late toBlob from closed capture and succeeds on new capture after reopening (M2)', async () => {
    const user = userEvent.setup()
    const firstStream = makeStream('cam-open-1')
    const secondStream = makeStream('cam-open-2')
    const blobCallbacks: BlobCallback[] = []

    Object.defineProperty(navigator, 'mediaDevices', {
      configurable: true,
      value: {
        getUserMedia: vi
          .fn()
          .mockResolvedValueOnce(firstStream.stream)
          .mockResolvedValueOnce(secondStream.stream),
        enumerateDevices: vi.fn().mockResolvedValue([]),
      },
    })
    HTMLCanvasElement.prototype.getContext = vi
      .fn()
      .mockReturnValue({ drawImage: vi.fn() }) as unknown as typeof origGetContext
    HTMLCanvasElement.prototype.toBlob = vi.fn((cb: BlobCallback) => {
      blobCallbacks.push(cb)
    })
    vi.mocked(uploadImage).mockResolvedValueOnce({
      image_id: 'reopened-img',
      width: 640,
      height: 480,
      format: 'JPEG',
      preview_url: '/api/v1/sessions/sess-1/images/reopened-img',
    })

    const onClose = vi.fn()
    const onCapturedUploaded = vi.fn()
    const { rerender } = render(
      <CameraCaptureModal
        open
        ensureSession={() => Promise.resolve('sess-1')}
        onClose={onClose}
        onCapturedUploaded={onCapturedUploaded}
      />,
    )

    const video1 = screen.getByLabelText('Live camera preview')
    Object.defineProperty(video1, 'videoWidth', { configurable: true, value: 640 })
    Object.defineProperty(video1, 'videoHeight', { configurable: true, value: 480 })
    await waitFor(() =>
      expect(screen.getByRole('button', { name: 'Capture photo' })).not.toBeDisabled(),
    )
    await user.click(screen.getByRole('button', { name: 'Capture photo' }))
    expect(blobCallbacks).toHaveLength(1)

    // Close and reopen modal rapidly.
    rerender(
      <CameraCaptureModal
        open={false}
        ensureSession={() => Promise.resolve('sess-1')}
        onClose={onClose}
        onCapturedUploaded={onCapturedUploaded}
      />,
    )
    expect(firstStream.stop).toHaveBeenCalled()

    rerender(
      <CameraCaptureModal
        open
        ensureSession={() => Promise.resolve('sess-1')}
        onClose={onClose}
        onCapturedUploaded={onCapturedUploaded}
      />,
    )
    const video2 = screen.getByLabelText('Live camera preview')
    Object.defineProperty(video2, 'videoWidth', { configurable: true, value: 640 })
    Object.defineProperty(video2, 'videoHeight', { configurable: true, value: 480 })
    await waitFor(() =>
      expect(screen.getByRole('button', { name: 'Capture photo' })).not.toBeDisabled(),
    )

    // Fire the stale blob callback from open #1 while open #2 is active!
    blobCallbacks[0](new Blob(['stale-from-first'], { type: 'image/jpeg' }))
    await Promise.resolve()
    await Promise.resolve()
    expect(uploadImage).not.toHaveBeenCalled()

    // Perform a brand-new capture in open #2 -> succeeds and uploads cleanly.
    await user.click(screen.getByRole('button', { name: 'Capture photo' }))
    expect(blobCallbacks).toHaveLength(2)
    blobCallbacks[1](new Blob(['fresh-from-second'], { type: 'image/jpeg' }))

    await waitFor(() => expect(onCapturedUploaded).toHaveBeenCalledTimes(1))
    expect(uploadImage).toHaveBeenCalledTimes(1)
    expect(onCapturedUploaded.mock.calls[0][1].image_id).toBe('reopened-img')
  })

  it('resets upload state on external close mid-upload and allows fresh capture after reopen (L-S4-COR-01)', async () => {
    const user = userEvent.setup()
    const firstStream = makeStream('cam-ext-1')
    const secondStream = makeStream('cam-ext-2')
    let firstSignal: AbortSignal | undefined
    let resolveFirstUpload: ((res: {
      image_id: string
      width: number
      height: number
      format: string
      preview_url: string
    }) => void) | null = null
    let rejectFirstUpload: ((err: unknown) => void) | null = null

    Object.defineProperty(navigator, 'mediaDevices', {
      configurable: true,
      value: {
        getUserMedia: vi
          .fn()
          .mockResolvedValueOnce(firstStream.stream)
          .mockResolvedValueOnce(secondStream.stream),
        enumerateDevices: vi.fn().mockResolvedValue([]),
      },
    })
    HTMLCanvasElement.prototype.getContext = vi
      .fn()
      .mockReturnValue({ drawImage: vi.fn() }) as unknown as typeof origGetContext
    HTMLCanvasElement.prototype.toBlob = vi.fn((cb: BlobCallback) => {
      cb(new Blob(['jpegbytes'], { type: 'image/jpeg' }))
    })
    vi.mocked(uploadImage)
      .mockImplementationOnce((_sid, _file, signal) => {
        firstSignal = signal
        return new Promise((resolve, reject) => {
          resolveFirstUpload = resolve
          rejectFirstUpload = reject
        })
      })
      .mockResolvedValueOnce({
        image_id: 'fresh-after-ext-close',
        width: 640,
        height: 480,
        format: 'JPEG',
        preview_url: '/api/v1/sessions/sess-1/images/fresh-after-ext-close',
      })

    const onClose = vi.fn()
    const onCapturedUploaded = vi.fn()
    const { rerender } = render(
      <CameraCaptureModal
        open
        ensureSession={() => Promise.resolve('sess-1')}
        onClose={onClose}
        onCapturedUploaded={onCapturedUploaded}
      />,
    )

    const video1 = screen.getByLabelText('Live camera preview')
    Object.defineProperty(video1, 'videoWidth', { configurable: true, value: 640 })
    Object.defineProperty(video1, 'videoHeight', { configurable: true, value: 480 })
    const captureBtn1 = await screen.findByRole('button', {
      name: 'Capture photo',
    })
    await waitFor(() => expect(captureBtn1).not.toBeDisabled())
    await user.click(captureBtn1)

    // Verify upload #1 is actively in flight.
    await waitFor(() => expect(uploadImage).toHaveBeenCalledTimes(1))
    expect(firstSignal?.aborted).toBe(false)
    expect(screen.getByRole('button', { name: /Uploading/i })).toBeDisabled()

    // Parent externally closes the modal while upload #1 is still pending.
    rerender(
      <CameraCaptureModal
        open={false}
        ensureSession={() => Promise.resolve('sess-1')}
        onClose={onClose}
        onCapturedUploaded={onCapturedUploaded}
      />,
    )
    expect(firstSignal?.aborted).toBe(true)
    expect(firstStream.stop).toHaveBeenCalled()

    // Reopen modal BEFORE upload #1 settles: Capture button MUST be enabled (isUploading reset!).
    rerender(
      <CameraCaptureModal
        open
        ensureSession={() => Promise.resolve('sess-1')}
        onClose={onClose}
        onCapturedUploaded={onCapturedUploaded}
      />,
    )
    const video2 = screen.getByLabelText('Live camera preview')
    Object.defineProperty(video2, 'videoWidth', { configurable: true, value: 640 })
    Object.defineProperty(video2, 'videoHeight', { configurable: true, value: 480 })
    const captureBtn2 = await screen.findByRole('button', {
      name: 'Capture photo',
    })
    await waitFor(() => expect(captureBtn2).not.toBeDisabled())

    // Late resolution of upload #1 must NOT trigger callbacks, close modal, or corrupt state.
    resolveFirstUpload?.({
      image_id: 'stale-first',
      width: 640,
      height: 480,
      format: 'JPEG',
      preview_url: '/stale-first',
    })
    await Promise.resolve()
    await Promise.resolve()
    expect(onCapturedUploaded).not.toHaveBeenCalled()
    expect(onClose).not.toHaveBeenCalled()
    expect(screen.getByRole('button', { name: 'Capture photo' })).not.toBeDisabled()

    // Even if an earlier aborted upload rejected late, it must not show an error banner.
    rejectFirstUpload?.(new Error('late abort'))
    await Promise.resolve()
    await Promise.resolve()
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()

    // Fresh capture and upload after reopening succeeds cleanly.
    await user.click(screen.getByRole('button', { name: 'Capture photo' }))
    await waitFor(() => expect(onCapturedUploaded).toHaveBeenCalledTimes(1))
    expect(uploadImage).toHaveBeenCalledTimes(2)
    expect(onCapturedUploaded.mock.calls[0][1].image_id).toBe(
      'fresh-after-ext-close',
    )
    expect(onClose).toHaveBeenCalledTimes(1)
  })

  it('clears obsolete uploadError on external close and reopen (L-S4-COR-01)', async () => {
    const user = userEvent.setup()
    const firstStream = makeStream('cam-err-1')
    const secondStream = makeStream('cam-err-2')

    Object.defineProperty(navigator, 'mediaDevices', {
      configurable: true,
      value: {
        getUserMedia: vi
          .fn()
          .mockResolvedValueOnce(firstStream.stream)
          .mockResolvedValueOnce(secondStream.stream),
        enumerateDevices: vi.fn().mockResolvedValue([]),
      },
    })
    HTMLCanvasElement.prototype.getContext = vi
      .fn()
      .mockReturnValue({ drawImage: vi.fn() }) as unknown as typeof origGetContext
    HTMLCanvasElement.prototype.toBlob = vi.fn((cb: BlobCallback) => {
      cb(new Blob(['jpegbytes'], { type: 'image/jpeg' }))
    })
    vi.mocked(uploadImage).mockRejectedValueOnce(new Error('network boom'))

    const { rerender } = render(
      <CameraCaptureModal
        open
        ensureSession={() => Promise.resolve('sess-1')}
        onClose={vi.fn()}
        onCapturedUploaded={vi.fn()}
      />,
    )

    const video1 = screen.getByLabelText('Live camera preview')
    Object.defineProperty(video1, 'videoWidth', { configurable: true, value: 640 })
    Object.defineProperty(video1, 'videoHeight', { configurable: true, value: 480 })
    await waitFor(() =>
      expect(screen.getByRole('button', { name: 'Capture photo' })).not.toBeDisabled(),
    )
    await user.click(screen.getByRole('button', { name: 'Capture photo' }))
    expect(await screen.findByRole('alert')).toBeInTheDocument()

    // Parent externally closes then reopens modal -> stale upload error is cleared.
    rerender(
      <CameraCaptureModal
        open={false}
        ensureSession={() => Promise.resolve('sess-1')}
        onClose={vi.fn()}
        onCapturedUploaded={vi.fn()}
      />,
    )
    rerender(
      <CameraCaptureModal
        open
        ensureSession={() => Promise.resolve('sess-1')}
        onClose={vi.fn()}
        onCapturedUploaded={vi.fn()}
      />,
    )

    await waitFor(() =>
      expect(screen.getByRole('button', { name: 'Capture photo' })).not.toBeDisabled(),
    )
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
  })
})
