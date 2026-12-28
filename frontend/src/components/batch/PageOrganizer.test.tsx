import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes } from 'react-router'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import {
  MultiPageProvider,
  type UploadQueueItem,
} from '../../contexts/MultiPageContext'
import { NotificationProvider } from '../../contexts/NotificationContext'
import { SessionProvider, useSession } from '../../contexts/SessionContext'
import type { PageResponse } from '../../types/api'
import ScannerWorkspace from '../workspace/ScannerWorkspace'
import ShortcutGuideModal from '../workspace/ShortcutGuideModal'
import PageOrganizer, { MAX_DOCUMENT_PAGES } from './PageOrganizer'

vi.mock('../../services/api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../services/api')>()
  return {
    ...actual,
    createSession: vi.fn(),
    deleteSession: vi.fn(),
    getPages: vi.fn(),
    listBatches: vi.fn(),
    updatePages: vi.fn(),
    scanDocument: vi.fn(),
    updateCorners: vi.fn(),
    enhanceDocument: vi.fn(),
  }
})

import {
  createSession,
  deleteSession,
  getPages,
  listBatches,
  scanDocument,
  updatePages,
} from '../../services/api'

function makePage(
  index: number,
  overrides: Partial<PageResponse> = {},
): PageResponse {
  return {
    page_id: `page-${index}`,
    image_id: `img-${index}`,
    order_index: index - 1,
    rotation_deg: 0,
    width: 600,
    height: 800,
    warped_width: 600,
    warped_height: 800,
    has_warped: true,
    has_enhanced: false,
    auto_detected: true,
    auto_detected_corners: [
      [10, 10],
      [590, 10],
      [590, 790],
      [10, 790],
    ],
    manual_corners: null,
    detection_confidence: 0.9,
    is_clipped: false,
    needs_manual_review: false,
    is_provisional: true,
    state_revision: 1,
    active_batch_id: null,
    thumbnail_url: `/api/v1/sessions/sess-1/images/img-${index}?variant=thumbnail&rot=0&rev=1`,
    created_at: '2026-12-27T10:00:00Z',
    updated_at: '2026-12-27T10:00:00Z',
    ...overrides,
  }
}

function makeUploadItem(imageId: string, name: string): UploadQueueItem {
  const file = new File(['x'], name, { type: 'image/png' })
  return {
    id: `u-${imageId}`,
    file,
    fileName: name,
    sizeBytes: file.size,
    status: 'uploaded',
    image: {
      image_id: imageId,
      width: 600,
      height: 800,
      format: 'PNG',
      preview_url: `/api/v1/sessions/sess-1/images/${imageId}`,
    },
    error: null,
    warning: null,
    retryable: false,
    uploadedAt: '2026-12-27T10:00:00Z',
  }
}

describe('PageOrganizer', () => {
  beforeEach(() => {
    vi.resetAllMocks()
  })

  afterEach(() => {
    cleanup()
  })

  it('toggles strip/grid views, renders lazy rotated thumbnails, reorders via Up/Down and drag-and-drop', async () => {
    const user = userEvent.setup()
    const onReorder = vi.fn().mockResolvedValue(true)
    const p1 = makePage(1, { rotation_deg: 90, state_revision: 3 })
    const p2 = makePage(2, { needs_manual_review: true, is_clipped: true })

    render(
      <MemoryRouter>
        <PageOrganizer
          sessionId="sess-1"
          pages={[p1, p2]}
          uploadQueue={[]}
          selectedPageIds={[]}
          lastRemovedPages={null}
          onSelectionChange={vi.fn()}
          onReorder={onReorder}
          onRotate={vi.fn().mockResolvedValue(true)}
          onInsertPages={vi.fn().mockResolvedValue(true)}
          onReplacePage={vi.fn().mockResolvedValue(true)}
          onRemovePages={vi.fn().mockResolvedValue(true)}
          onUndoRemove={vi.fn().mockResolvedValue(true)}
        />
      </MemoryRouter>,
    )

    const thumb1 = screen.getByAltText('Page 1 thumbnail')
    expect(thumb1).toHaveAttribute('loading', 'lazy')
    expect(thumb1.getAttribute('src')).toContain(
      'variant=thumbnail&rot=90&rev=3',
    )
    expect(screen.getByText('Landscape · 90°')).toBeInTheDocument()
    expect(screen.getByText('Needs review')).toBeInTheDocument()
    expect(screen.getByText('Clipped')).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: 'Grid view' }))
    expect(
      screen.getByRole('button', { name: 'Grid view' }),
    ).toHaveAttribute('aria-pressed', 'true')

    await user.click(screen.getByRole('button', { name: 'Move page 2 up' }))
    expect(onReorder).toHaveBeenCalledWith(['page-2', 'page-1'])

    const card1 = document.querySelector('[data-page-id="page-1"]')!
    const card2 = document.querySelector('[data-page-id="page-2"]')!
    const dataTransfer = {
      effectAllowed: 'move',
      setData: vi.fn(),
      getData: vi.fn(() => 'page-1'),
    }
    fireEvent.dragStart(card1, { dataTransfer })
    fireEvent.dragOver(card2, { dataTransfer })
    fireEvent.drop(card2, { dataTransfer })
    expect(onReorder).toHaveBeenLastCalledWith(['page-2', 'page-1'])
  })

  it('supports single/multi rotation, insert, replace, remove confirmation, undo, locked page, and 100-page cap', async () => {
    const user = userEvent.setup()
    const onRotate = vi.fn().mockResolvedValue(true)
    const onInsertPages = vi.fn().mockResolvedValue(true)
    const onReplacePage = vi.fn().mockResolvedValue(true)
    const onRemovePages = vi.fn().mockResolvedValue(true)
    const onUndoRemove = vi.fn().mockResolvedValue(true)

    const p1 = makePage(1)
    const p2 = makePage(2, { active_batch_id: 'batch-lock' })

    const { rerender } = render(
      <MemoryRouter>
        <PageOrganizer
          sessionId="sess-1"
          pages={[p1, p2]}
          uploadQueue={[makeUploadItem('img-extra', 'extra.png')]}
          selectedPageIds={['page-1']}
          lastRemovedPages={{
            pages: [makePage(3)],
            restoreEntries: [{ imageId: 'img-3', insertIndex: 1 }],
          }}
          onSelectionChange={vi.fn()}
          onReorder={vi.fn().mockResolvedValue(true)}
          onRotate={onRotate}
          onInsertPages={onInsertPages}
          onReplacePage={onReplacePage}
          onRemovePages={onRemovePages}
          onUndoRemove={onUndoRemove}
        />
      </MemoryRouter>,
    )

    // Locked page controls are disabled with 409 explanation.
    expect(screen.getByText(/Locked \(409 while busy\)/)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Rotate page 2 +90 degrees' })).toBeDisabled()
    expect(screen.getByRole('button', { name: 'Remove page 2' })).toBeDisabled()

    // Single & bulk rotation
    await user.click(screen.getByRole('button', { name: 'Rotate selected pages -90 degrees' }))
    expect(onRotate).toHaveBeenCalledWith(['page-1'], -90)
    await user.click(screen.getByRole('button', { name: 'Rotate page 1 180 degrees' }))
    expect(onRotate).toHaveBeenCalledWith(['page-1'], 180)

    // Insert at 1-based position 1 -> insert_index 0
    await user.selectOptions(screen.getByLabelText('Image to append or insert'), 'img-extra')
    await user.type(screen.getByLabelText('Insert position (1-based, optional)'), '1')
    await user.click(screen.getByRole('button', { name: 'Insert page' }))
    expect(onInsertPages).toHaveBeenCalledWith(['img-extra'], 0)

    // Replace page 1
    await user.click(screen.getByRole('button', { name: 'Replace page 1' }))
    await user.click(screen.getByRole('checkbox', { name: 'Preserve rotation' }))
    await user.click(screen.getByRole('button', { name: 'Confirm replace' }))
    expect(onReplacePage).toHaveBeenCalledWith('page-1', 'img-extra', true)

    // Remove confirmation + undo
    await user.click(screen.getByRole('button', { name: 'Remove page 1' }))
    await user.click(screen.getByRole('button', { name: 'Confirm remove' }))
    expect(onRemovePages).toHaveBeenCalledWith(['page-1'])
    await user.click(screen.getByRole('button', { name: 'Undo remove' }))
    expect(onUndoRemove).toHaveBeenCalledTimes(1)

    // 100-page cap banner disables adding
    const hundred = Array.from({ length: MAX_DOCUMENT_PAGES }, (_, i) => makePage(i + 1))
    rerender(
      <MemoryRouter>
        <PageOrganizer
          sessionId="sess-1"
          pages={hundred}
          uploadQueue={[makeUploadItem('img-over', 'over.png')]}
          selectedPageIds={[]}
          lastRemovedPages={null}
          onSelectionChange={vi.fn()}
          onReorder={vi.fn().mockResolvedValue(true)}
          onRotate={onRotate}
          onInsertPages={onInsertPages}
          onReplacePage={onReplacePage}
          onRemovePages={onRemovePages}
          onUndoRemove={onUndoRemove}
        />
      </MemoryRouter>,
    )
    expect(screen.getByText('100-page limit reached')).toBeInTheDocument()
  })

  it('rolls back optimistic reorder on API failure in MultiPageContext', async () => {
    const user = userEvent.setup()
    vi.mocked(createSession).mockResolvedValue({
      session_id: 'sess-rb',
      created_at: '2026-12-27T10:00:00Z',
      expires_at: '2026-12-27T11:00:00Z',
    })
    vi.mocked(deleteSession).mockResolvedValue({
      session_id: 'sess-rb',
      deleted: true,
      files_removed: 0,
    })
    vi.mocked(getPages).mockResolvedValue({
      pages: [makePage(1), makePage(2)],
      total_pages: 2,
      max_pages: 100,
    })
    vi.mocked(listBatches).mockResolvedValue({ batches: [], total_batches: 0 })
    vi.mocked(updatePages).mockRejectedValueOnce(new Error('network boom'))

    function Harness() {
      const { ensureSession } = useSession()
      return (
        <button type="button" onClick={() => void ensureSession()}>
          Activate
        </button>
      )
    }

    const { useMultiPage } = await import('../../contexts/MultiPageContext')
    function ConnectedOrganizer() {
      const mp = useMultiPage()
      return (
        <PageOrganizer
          sessionId="sess-rb"
          pages={mp.pages}
          uploadQueue={[]}
          selectedPageIds={[]}
          lastRemovedPages={null}
          onSelectionChange={vi.fn()}
          onReorder={mp.reorderPages}
          onRotate={mp.rotatePages}
          onInsertPages={mp.insertPages}
          onReplacePage={mp.replacePage}
          onRemovePages={mp.removePages}
          onUndoRemove={mp.undoRemovePages}
        />
      )
    }

    render(
      <MemoryRouter>
        <NotificationProvider>
          <SessionProvider>
            <MultiPageProvider>
              <Harness />
              <ConnectedOrganizer />
            </MultiPageProvider>
          </SessionProvider>
        </NotificationProvider>
      </MemoryRouter>,
    )

    await user.click(screen.getByRole('button', { name: 'Activate' }))
    await waitFor(() => expect(screen.getAllByText(/Page [12]/).length).toBeGreaterThanOrEqual(2))

    await user.click(screen.getByRole('button', { name: 'Move page 2 up' }))
    await waitFor(() => {
      const ids = Array.from(document.querySelectorAll('[data-page-id]')).map((el) =>
        el.getAttribute('data-page-id'),
      )
      expect(ids).toEqual(['page-1', 'page-2'])
    })
  })

  it('strictly validates 1-based insert positions and rejects malformed inputs (S5-R05)', async () => {
    const user = userEvent.setup()
    const onInsertPages = vi.fn().mockResolvedValue(true)
    render(
      <MemoryRouter>
        <PageOrganizer
          sessionId="sess-1"
          pages={[makePage(1), makePage(2)]}
          uploadQueue={[makeUploadItem('img-extra', 'extra.png')]}
          selectedPageIds={[]}
          lastRemovedPages={null}
          onSelectionChange={vi.fn()}
          onReorder={vi.fn().mockResolvedValue(true)}
          onRotate={vi.fn().mockResolvedValue(true)}
          onInsertPages={onInsertPages}
          onReplacePage={vi.fn().mockResolvedValue(true)}
          onRemovePages={vi.fn().mockResolvedValue(true)}
          onUndoRemove={vi.fn().mockResolvedValue(true)}
        />
      </MemoryRouter>,
    )

    const select = screen.getByLabelText('Image to append or insert')
    const posInput = screen.getByLabelText('Insert position (1-based, optional)')
    await user.selectOptions(select, 'img-extra')

    for (const invalid of [
      '0',
      '2abc',
      'abc2',
      '3.5',
      '-1',
      '   ',
      '4',
      '999999999999999999999',
    ]) {
      fireEvent.change(posInput, { target: { value: invalid } })
      expect(posInput, `expected "${invalid}" aria-invalid`).toHaveAttribute(
        'aria-invalid',
        'true',
      )
      expect(screen.getByRole('alert')).toBeInTheDocument()
      expect(screen.getByRole('button', { name: 'Insert page' })).toBeDisabled()
    }
    expect(onInsertPages).not.toHaveBeenCalled()

    // Valid lower and middle positions map 1-based -> 0-based.
    fireEvent.change(posInput, { target: { value: '1' } })
    expect(posInput).toHaveAttribute('aria-invalid', 'false')
    await user.click(screen.getByRole('button', { name: 'Insert page' }))
    expect(onInsertPages).toHaveBeenLastCalledWith(['img-extra'], 0)

    await user.selectOptions(select, 'img-extra')
    fireEvent.change(posInput, { target: { value: '2' } })
    expect(posInput).toHaveAttribute('aria-invalid', 'false')
    await user.click(screen.getByRole('button', { name: 'Insert page' }))
    expect(onInsertPages).toHaveBeenLastCalledWith(['img-extra'], 1)

    // Valid upper boundary (3 for 2 pages -> 0-based index 2).
    await user.selectOptions(select, 'img-extra')
    fireEvent.change(posInput, { target: { value: '3' } })
    expect(posInput).toHaveAttribute('aria-invalid', 'false')
    await user.click(screen.getByRole('button', { name: 'Insert page' }))
    expect(onInsertPages).toHaveBeenLastCalledWith(['img-extra'], 2)

    // Empty string preserves optional append semantics (insertIndex = null).
    await user.selectOptions(select, 'img-extra')
    await user.click(screen.getByRole('button', { name: 'Append page' }))
    expect(onInsertPages).toHaveBeenLastCalledWith(['img-extra'], null)
  })
})

describe('F61 handoff and F89 keyboard navigation', () => {
  beforeEach(() => {
    vi.resetAllMocks()
    vi.mocked(createSession).mockResolvedValue({
      session_id: 'sess-f61',
      created_at: '2026-12-27T10:00:00Z',
      expires_at: '2026-12-27T11:00:00Z',
    })
    vi.mocked(deleteSession).mockResolvedValue({
      session_id: 'sess-f61',
      deleted: true,
      files_removed: 0,
    })
    vi.mocked(listBatches).mockResolvedValue({ batches: [], total_batches: 0 })
    vi.mocked(scanDocument).mockResolvedValue({
      scan_id: 'scan-1',
      width: 600,
      height: 800,
      preview_url: '/api/v1/sessions/sess-f61/images/img-1?variant=warped_preview',
      ordered_corners: [
        [10, 10],
        [590, 10],
        [590, 790],
        [10, 790],
      ],
      auto_detected: true,
    })
  })

  afterEach(() => {
    cleanup()
  })

  function AutoSession({ children }: { children: React.ReactNode }) {
    const { ensureSession, status } = useSession()
    return (
      <>
        {status === 'idle' && (
          <button type="button" onClick={() => void ensureSession()}>
            Start Session
          </button>
        )}
        {children}
      </>
    )
  }

  it('hydrates requested batch page, refreshes pages on scan, navigates via F89 shortcuts, and suppresses inside inputs/modals', async () => {
    const user = userEvent.setup()
    vi.mocked(getPages)
      .mockResolvedValueOnce({
        pages: [makePage(1, { state_revision: 1 }), makePage(2, { state_revision: 1 })],
        total_pages: 2,
        max_pages: 100,
      })
      .mockResolvedValueOnce({
        pages: [makePage(1, { state_revision: 2 }), makePage(2, { state_revision: 1 })],
        total_pages: 2,
        max_pages: 100,
      })

    render(
      <MemoryRouter initialEntries={['/?imageId=img-1&from=batch']}>
        <NotificationProvider>
          <SessionProvider>
            <MultiPageProvider>
              <AutoSession>
                <Routes>
                  <Route path="/" element={<ScannerWorkspace />} />
                  <Route path="/batch" element={<h1>Batch Destination</h1>} />
                </Routes>
              </AutoSession>
            </MultiPageProvider>
          </SessionProvider>
        </NotificationProvider>
      </MemoryRouter>,
    )

    await user.click(screen.getByRole('button', { name: 'Start Session' }))
    expect(await screen.findByText('Page 1 of 2')).toBeInTheDocument()
    expect(
      screen.getByRole('link', { name: 'Back to Batch / Pages' }),
    ).toHaveAttribute('href', '/batch')

    // Scanning edits ONLY img-1 and triggers refreshPages() for state_revision bump.
    await user.click(screen.getByRole('button', { name: /Scan document/i }))
    await waitFor(() => expect(scanDocument).toHaveBeenCalledTimes(1))
    expect(vi.mocked(scanDocument).mock.calls[0][1]).toBe('img-1')
    await waitFor(() => expect(getPages).toHaveBeenCalledTimes(2))

    // F89 suppressed inside editable input.
    const input = document.createElement('input')
    document.body.appendChild(input)
    input.focus()
    fireEvent.keyDown(input, { key: ']' })
    expect(screen.getByText('Page 1 of 2')).toBeInTheDocument()
    input.remove()

    // F89 suppressed while ShortcutGuideModal dialog is open.
    await user.click(screen.getByRole('button', { name: 'Shortcuts (?)' }))
    expect(screen.getByRole('dialog')).toBeInTheDocument()
    fireEvent.keyDown(window, { key: ']' })
    expect(screen.getByText('Page 1 of 2')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Close shortcut guide' }))

    // F89 ']' advances to Page 2 of 2; Alt+ArrowLeft returns to Page 1 of 2.
    fireEvent.keyDown(window, { key: ']' })
    expect(await screen.findByText('Page 2 of 2')).toBeInTheDocument()
    fireEvent.keyDown(window, { key: 'ArrowLeft', altKey: true })
    expect(await screen.findByText('Page 1 of 2')).toBeInTheDocument()

    // Back link navigates cleanly.
    await user.click(screen.getByRole('link', { name: 'Back to Batch / Pages' }))
    expect(screen.getByRole('heading', { name: 'Batch Destination' })).toBeInTheDocument()
  })

  it('suppresses F89 shortcuts for single-page stack and normal / mode, and lists them in ShortcutGuideModal', async () => {
    const user = userEvent.setup()
    vi.mocked(getPages).mockResolvedValue({
      pages: [makePage(1)],
      total_pages: 1,
      max_pages: 100,
    })

    const { unmount } = render(
      <MemoryRouter initialEntries={['/?imageId=img-1&from=batch']}>
        <NotificationProvider>
          <SessionProvider>
            <MultiPageProvider>
              <AutoSession>
                <ScannerWorkspace />
              </AutoSession>
            </MultiPageProvider>
          </SessionProvider>
        </NotificationProvider>
      </MemoryRouter>,
    )

    await user.click(screen.getByRole('button', { name: 'Start Session' }))
    expect(await screen.findByText('Page 1 of 1')).toBeInTheDocument()
    fireEvent.keyDown(window, { key: ']' })
    expect(screen.getByText('Page 1 of 1')).toBeInTheDocument()
    unmount()

    render(<ShortcutGuideModal open onClose={vi.fn()} />)
    expect(screen.getByText('Previous page (multi-page edit)')).toBeInTheDocument()
    expect(screen.getByText('Next page (multi-page edit)')).toBeInTheDocument()
  })
})
