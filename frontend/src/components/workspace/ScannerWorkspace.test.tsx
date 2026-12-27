import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { NotificationProvider } from '../../contexts/NotificationContext'
import { SessionProvider } from '../../contexts/SessionContext'
import ScannerWorkspace from './ScannerWorkspace'

vi.mock('../../services/api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../services/api')>()
  return {
    ...actual,
    createSession: vi.fn(),
    deleteSession: vi.fn(),
    uploadImage: vi.fn(),
    deleteImage: vi.fn(),
    scanDocument: vi.fn(),
    updateCorners: vi.fn(),
  }
})

import {
  createSession,
  deleteImage,
  deleteSession,
  scanDocument,
  updateCorners,
  uploadImage,
} from '../../services/api'

function renderWorkspace() {
  return render(
    <NotificationProvider>
      <SessionProvider>
        <ScannerWorkspace />
      </SessionProvider>
    </NotificationProvider>,
  )
}

function makeFile(name: string, type = 'image/png', size = 64) {
  return new File([new Uint8Array(size)], name, { type })
}

describe('ScannerWorkspace', () => {
  const createObjectUrlMock = vi.fn(() => 'blob:mock-preview')
  const revokeObjectUrlMock = vi.fn()

  beforeEach(() => {
    vi.clearAllMocks()
    createObjectUrlMock.mockReturnValue('blob:mock-preview')
    vi.stubGlobal('URL', {
      ...URL,
      createObjectURL: createObjectUrlMock,
      revokeObjectURL: revokeObjectUrlMock,
    })
    vi.mocked(createSession).mockResolvedValue({
      session_id: 'sess-123',
      created_at: '2026-12-25T10:00:00.000Z',
      expires_at: '2026-12-25T10:30:00.000Z',
    })
    vi.mocked(deleteSession).mockResolvedValue({
      session_id: 'sess-123',
      deleted: true,
      files_removed: 1,
    })
    vi.mocked(deleteImage).mockResolvedValue({
      image_id: 'img-1',
      deleted: true,
    })
  })

  afterEach(() => {
    cleanup()
    vi.unstubAllGlobals()
  })

  it('renders empty state with exact privacy statement, F01 PARTIAL, and Plan R-15 notes', () => {
    renderWorkspace()

    expect(
      screen.getByRole('heading', { name: 'Document Workspace' }),
    ).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Select image' })).toBeInTheDocument()
    expect(
      screen.getByText(
        'Images are sent to the configured Document Scanner backend for processing. The Phase 5 frontend does not directly call external AI or third-party services. Any downstream processing depends on the backend deployment and configuration.',
      ),
    ).toBeInTheDocument()
    expect(screen.getByText(/Plan R-15/i)).toBeInTheDocument()
    expect(screen.getByText(/F01 remains PARTIAL/i)).toBeInTheDocument()
  })

  it('uploads an image, displays preview metadata, and removes it cleanly', async () => {
    const user = userEvent.setup()
    vi.mocked(uploadImage).mockResolvedValue({
      image_id: 'img-1',
      width: 800,
      height: 1000,
      format: 'PNG',
      preview_url: '/api/v1/sessions/sess-123/images/img-1',
    })

    renderWorkspace()

    const fileInput = screen.getByLabelText('Choose document image file')
    await user.upload(fileInput, makeFile('first.png'))

    expect(await screen.findByText('first.png')).toBeInTheDocument()
    expect(screen.getByText('800 × 1000 px')).toBeInTheDocument()
    expect(screen.getByText('sess-123')).toBeInTheDocument()
    expect(
      screen.getByRole('button', { name: /detect boundary/i }),
    ).toBeInTheDocument()
    expect(
      screen.getByRole('button', { name: /scan document/i }),
    ).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: 'Remove image' }))

    await waitFor(() => {
      expect(deleteImage).toHaveBeenCalledWith('sess-123', 'img-1')
    })
    expect(
      await screen.findByRole('button', { name: 'Select image' }),
    ).toBeInTheDocument()
  })

  it('clears active image and resets backend session on Start new session', async () => {
    const user = userEvent.setup()
    vi.mocked(uploadImage).mockResolvedValue({
      image_id: 'img-1',
      width: 800,
      height: 1000,
      format: 'PNG',
      preview_url: '/api/v1/sessions/sess-123/images/img-1',
    })

    renderWorkspace()

    await user.upload(
      screen.getByLabelText('Choose document image file'),
      makeFile('doc.png'),
    )
    expect(await screen.findByText('doc.png')).toBeInTheDocument()

    await user.click(
      screen.getByRole('button', { name: 'Start new session' }),
    )

    expect(deleteSession).toHaveBeenCalledWith('sess-123')
    expect(revokeObjectUrlMock).toHaveBeenCalledWith('blob:mock-preview')
    expect(
      await screen.findByRole('button', { name: 'Select image' }),
    ).toBeInTheDocument()
    expect(screen.queryByText('doc.png')).not.toBeInTheDocument()
  })

  it('shows exactly one dismissible alert on preview load failure', async () => {
    const user = userEvent.setup()
    vi.mocked(uploadImage).mockResolvedValue({
      image_id: 'img-1',
      width: 800,
      height: 1000,
      format: 'PNG',
      preview_url: '/api/v1/sessions/sess-123/images/img-1',
    })

    renderWorkspace()

    await user.upload(
      screen.getByLabelText('Choose document image file'),
      makeFile('broken.png'),
    )

    const img = await screen.findByRole('img')
    fireEvent.error(img)

    const alerts = await screen.findAllByRole('alert')
    expect(alerts).toHaveLength(1)
    expect(alerts[0]).toHaveTextContent('Preview Unavailable')

    await user.click(
      screen.getByRole('button', { name: 'Dismiss Preview Unavailable' }),
    )
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
  })

  it('shows upload cancellation control while uploading and discloses Plan R-15', async () => {
    const user = userEvent.setup()
    let rejectUpload!: (reason?: unknown) => void
    vi.mocked(uploadImage).mockImplementation(
      (_sid, _file, signal) =>
        new Promise((_resolve, reject) => {
          rejectUpload = reject
          signal?.addEventListener('abort', () => {
            reject(Object.assign(new Error('Aborted'), { name: 'AbortError' }))
          })
        }),
    )

    renderWorkspace()

    await user.upload(
      screen.getByLabelText('Choose document image file'),
      makeFile('slow.png'),
    )

    expect(await screen.findByText('Uploading document…')).toBeInTheDocument()
    expect(
      screen.getAllByText(/does not guarantee server-side rollback/i).length,
    ).toBeGreaterThanOrEqual(1)

    await user.click(screen.getByRole('button', { name: 'Cancel upload' }))

    expect(
      await screen.findByRole('button', { name: 'Select image' }),
    ).toBeInTheDocument()
    // Ensure promise settles cleanly if not already rejected.
    rejectUpload?.(new Error('done'))
  })

  it('rejects BMP files inline without calling session or upload APIs', async () => {
    const user = userEvent.setup({ applyAccept: false })
    renderWorkspace()

    const bmp = makeFile('legacy.bmp', 'image/bmp')
    await user.upload(screen.getByLabelText('Choose document image file'), bmp)

    expect(await screen.findByRole('alert')).toHaveTextContent(
      /not currently supported/i,
    )
    expect(createSession).not.toHaveBeenCalled()
    expect(uploadImage).not.toHaveBeenCalled()
  })

  it('handles Reset (X) and Apply (Ctrl+Enter) shortcuts and pauses them inside inputs', async () => {
    const user = userEvent.setup()
    vi.mocked(createSession).mockResolvedValue({
      session_id: 's-11111111-1111-4111-8111-111111111111',
      created_at: '2026-12-26T00:00:00Z',
      expires_at: '2026-12-26T01:00:00Z',
    })
    vi.mocked(uploadImage).mockResolvedValue({
      image_id: 'i-11111111-1111-4111-8111-111111111111',
      width: 800,
      height: 1000,
      format: 'PNG',
      preview_url: '/api/v1/sessions/s/images/i',
    })
    vi.mocked(updateCorners).mockResolvedValue({
      corners: [
        [40, 50],
        [759, 50],
        [759, 949],
        [40, 949],
      ],
      is_valid: true,
      preview_url: '/api/v1/sessions/s/images/i?variant=original',
    })
    vi.mocked(scanDocument).mockResolvedValue({
      scan_id: 'c-11111111-1111-4111-8111-111111111111',
      width: 720,
      height: 900,
      preview_url: '/api/v1/sessions/s/images/i?variant=warped_preview',
      ordered_corners: [
        [40, 50],
        [759, 50],
        [759, 949],
        [40, 949],
      ],
      auto_detected: false,
    })

    renderWorkspace()
    await user.upload(
      screen.getByLabelText('Choose document image file'),
      makeFile('doc.png'),
    )
    expect(await screen.findByText('Adjust corners')).toBeInTheDocument()

    // Enter adjust mode and nudge TL X away from default 40 -> 120
    await user.click(screen.getByRole('button', { name: 'Adjust corners' }))
    const tlX = screen.getByLabelText('TL X coordinate') as HTMLInputElement
    fireEvent.change(tlX, { target: { value: '120' } })
    expect(tlX.value).toBe('120')

    // Pressing X INSIDE the numeric input must NOT reset corners
    fireEvent.keyDown(tlX, { key: 'x' })
    expect(tlX.value).toBe('120')

    // Pressing Ctrl+Enter INSIDE the input must NOT trigger Apply
    fireEvent.keyDown(tlX, { key: 'Enter', ctrlKey: true })
    expect(updateCorners).not.toHaveBeenCalled()

    // Pressing X OUTSIDE inputs resets corners back to inset default (40)
    fireEvent.keyDown(window, { key: 'x' })
    expect((screen.getByLabelText('TL X coordinate') as HTMLInputElement).value).toBe('40')

    // Pressing Ctrl+Enter OUTSIDE inputs saves corners & runs scan
    fireEvent.keyDown(window, { key: 'Enter', ctrlKey: true })
    await waitFor(() => {
      expect(updateCorners).toHaveBeenCalledTimes(1)
    })
    await waitFor(() => {
      expect(scanDocument).toHaveBeenCalled()
    })
  })
})
