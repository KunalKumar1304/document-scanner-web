import { act, renderHook } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { useCameraCapture } from './useCameraCapture'

function makeMockStream(deviceId = 'cam-1') {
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

describe('useCameraCapture', () => {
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

  it('requests camera permission, enumerates devices, captures JPEG, switches, and stops tracks on unmount', async () => {
    const first = makeMockStream('cam-back')
    const second = makeMockStream('cam-front')
    const getUserMedia = vi
      .fn()
      .mockResolvedValueOnce(first.stream)
      .mockResolvedValueOnce(second.stream)
    const enumerateDevices = vi.fn().mockResolvedValue([
      { kind: 'videoinput', deviceId: 'cam-back', label: 'Back Camera' },
      { kind: 'videoinput', deviceId: 'cam-front', label: 'Front Camera' },
      { kind: 'audioinput', deviceId: 'mic-1', label: 'Mic' },
    ])
    Object.defineProperty(navigator, 'mediaDevices', {
      configurable: true,
      value: { getUserMedia, enumerateDevices },
    })

    const drawImage = vi.fn()
    HTMLCanvasElement.prototype.getContext = vi
      .fn()
      .mockReturnValue({ drawImage }) as unknown as typeof origGetContext
    HTMLCanvasElement.prototype.toBlob = vi.fn((cb: BlobCallback) => {
      cb(new Blob(['jpegdata'], { type: 'image/jpeg' }))
    })

    const { result, unmount } = renderHook(() => useCameraCapture())

    await act(async () => {
      const ok = await result.current.startCamera()
      expect(ok).toBe(true)
    })
    expect(getUserMedia).toHaveBeenCalledWith({
      video: { facingMode: { ideal: 'environment' } },
      audio: false,
    })
    expect(result.current.status).toBe('active')
    expect(result.current.devices).toHaveLength(2)

    const fakeVideo = {
      videoWidth: 640,
      videoHeight: 480,
    } as HTMLVideoElement
    let captured: File | null = null
    await act(async () => {
      captured = await result.current.captureFromVideo(fakeVideo)
    })
    expect(captured).not.toBeNull()
    expect(captured!.type).toBe('image/jpeg')
    expect(drawImage).toHaveBeenCalledWith(fakeVideo, 0, 0, 640, 480)
    expect(localStorage.length).toBe(0)

    // Switch camera stops previous tracks BEFORE starting new stream
    await act(async () => {
      const ok = await result.current.switchCamera()
      expect(ok).toBe(true)
    })
    expect(first.stop).toHaveBeenCalledTimes(1)
    expect(getUserMedia).toHaveBeenLastCalledWith({
      video: { deviceId: { exact: 'cam-front' } },
      audio: false,
    })

    unmount()
    expect(second.stop).toHaveBeenCalledTimes(1)
  })

  it('reports insecure origin without calling getUserMedia', async () => {
    Object.defineProperty(window, 'isSecureContext', {
      configurable: true,
      value: false,
    })
    const getUserMedia = vi.fn()
    Object.defineProperty(navigator, 'mediaDevices', {
      configurable: true,
      value: { getUserMedia, enumerateDevices: vi.fn() },
    })

    const { result } = renderHook(() => useCameraCapture())
    await act(async () => {
      const ok = await result.current.startCamera()
      expect(ok).toBe(false)
    })
    expect(getUserMedia).not.toHaveBeenCalled()
    expect(result.current.error?.code).toBe('camera_insecure_origin')
  })

  it.each([
    ['NotAllowedError', 'camera_permission_denied'],
    ['NotFoundError', 'camera_not_found'],
    ['NotReadableError', 'camera_in_use'],
  ])('maps %s to %s', async (domName, expectedCode) => {
    const err = new DOMException('boom', domName)
    Object.defineProperty(navigator, 'mediaDevices', {
      configurable: true,
      value: {
        getUserMedia: vi.fn().mockRejectedValue(err),
        enumerateDevices: vi.fn(),
      },
    })

    const { result } = renderHook(() => useCameraCapture())
    await act(async () => {
      await result.current.startCamera()
    })
    expect(result.current.status).toBe('error')
    expect(result.current.error?.code).toBe(expectedCode)
  })

  it('stops tracks and sets camera_capture_failed when canvas.toBlob returns null', async () => {
    const mock = makeMockStream('cam-1')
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
    HTMLCanvasElement.prototype.toBlob = vi.fn((cb: BlobCallback) => cb(null))

    const { result } = renderHook(() => useCameraCapture())
    await act(async () => {
      await result.current.startCamera()
    })
    await act(async () => {
      const file = await result.current.captureFromVideo({
        videoWidth: 320,
        videoHeight: 240,
      } as HTMLVideoElement)
      expect(file).toBeNull()
    })
    expect(result.current.error?.code).toBe('camera_capture_failed')
    expect(mock.stop).toHaveBeenCalledTimes(1)
  })

  it('stops late-resolving stream tracks immediately if unmounted while pending', async () => {
    let resolveMedia: ((s: MediaStream) => void) | null = null
    const mock = makeMockStream('cam-late')
    Object.defineProperty(navigator, 'mediaDevices', {
      configurable: true,
      value: {
        getUserMedia: vi.fn(
          () =>
            new Promise<MediaStream>((resolve) => {
              resolveMedia = resolve
            }),
        ),
        enumerateDevices: vi.fn(),
      },
    })

    const { result, unmount } = renderHook(() => useCameraCapture())
    let pending!: Promise<boolean>
    await act(async () => {
      pending = result.current.startCamera()
    })
    unmount()
    await act(async () => {
      resolveMedia?.(mock.stream)
      await pending
    })
    expect(mock.stop).toHaveBeenCalledTimes(1)
  })

  it('invalidates pending canvas.toBlob result and stops tracks on explicit cancelCapture', async () => {
    const mock = makeMockStream('cam-cancel')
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

    const { result } = renderHook(() => useCameraCapture())
    await act(async () => {
      await result.current.startCamera()
    })

    let capturePromise!: Promise<File | null>
    await act(async () => {
      capturePromise = result.current.captureFromVideo({
        videoWidth: 320,
        videoHeight: 240,
      } as HTMLVideoElement)
    })
    expect(pendingBlobCb).not.toBeNull()

    act(() => {
      result.current.cancelCapture()
    })
    expect(mock.stop).toHaveBeenCalledTimes(1)
    expect(result.current.status).toBe('idle')

    let capturedFile: File | null = null
    await act(async () => {
      pendingBlobCb?.(new Blob(['late-jpeg'], { type: 'image/jpeg' }))
      capturedFile = await capturePromise
    })
    expect(capturedFile).toBeNull()
    expect(result.current.error).toBeNull()
  })
})
