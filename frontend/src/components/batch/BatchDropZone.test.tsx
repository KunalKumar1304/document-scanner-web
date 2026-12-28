import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { UploadQueueItem } from '../../contexts/MultiPageContext'
import BatchDropZone from './BatchDropZone'

function makeQueueItem(
  overrides: Partial<UploadQueueItem>,
): UploadQueueItem {
  const file = new File(['x'], overrides.fileName ?? 'doc.png', {
    type: 'image/png',
  })
  return {
    id: 'u-1',
    file,
    fileName: file.name,
    sizeBytes: file.size,
    status: 'uploaded',
    image: null,
    error: null,
    warning: null,
    retryable: false,
    uploadedAt: null,
    ...overrides,
  }
}

describe('BatchDropZone', () => {
  afterEach(() => {
    cleanup()
  })

  it('supports multi-file picker, drag-and-drop, camera trigger, and chunk notice', () => {
    const onFilesSelected = vi.fn()
    const onOpenCamera = vi.fn()

    render(
      <BatchDropZone
        queue={[]}
        chunkNotice="Selected 25 files. Valid files will be uploaded sequentially in 2 requests of up to 20 files each."
        onFilesSelected={onFilesSelected}
        onOpenCamera={onOpenCamera}
        onRetryItem={vi.fn()}
        onDismissItem={vi.fn()}
        onClearUploaded={vi.fn()}
      />,
    )

    expect(screen.getByText('Chunked upload')).toBeInTheDocument()

    const input = screen.getByLabelText(
      'Choose multiple document image files',
    ) as HTMLInputElement
    const f1 = new File(['a'], 'a.png', { type: 'image/png' })
    const f2 = new File(['b'], 'b.jpg', { type: 'image/jpeg' })
    fireEvent.change(input, { target: { files: [f1, f2] } })
    expect(onFilesSelected).toHaveBeenCalledWith([f1, f2])

    const zone = screen.getByText('Add multiple document images').closest('div')!
    fireEvent.dragEnter(zone, { dataTransfer: { types: ['Files'] } })
    fireEvent.drop(zone, {
      dataTransfer: { types: ['Files'], files: [f1] },
    })
    expect(onFilesSelected).toHaveBeenCalledTimes(2)

    fireEvent.click(screen.getByRole('button', { name: 'Capture with camera' }))
    expect(onOpenCamera).toHaveBeenCalledTimes(1)
  })

  it('displays per-file statuses, dismisses rejected files, retries recoverable errors, and disables during closing', async () => {
    const user = userEvent.setup()
    const onRetryItem = vi.fn()
    const onDismissItem = vi.fn()
    const onClearUploaded = vi.fn()

    const queue: UploadQueueItem[] = [
      makeQueueItem({ id: '1', fileName: 'ok.png', status: 'uploaded' }),
      makeQueueItem({ id: '2', fileName: 'val.png', status: 'validating' }),
      makeQueueItem({ id: '3', fileName: 'up.png', status: 'uploading' }),
      makeQueueItem({
        id: '4',
        fileName: 'netfail.jpg',
        status: 'rejected',
        retryable: true,
        error: {
          title: 'Cannot Reach Backend',
          message: 'Network failed.',
          recoveryHint: 'Retry.',
          retryable: true,
          actionType: 'check_backend',
          correlationId: null,
          code: 'network_error',
        },
      }),
    ]

    const { rerender } = render(
      <BatchDropZone
        queue={queue}
        onFilesSelected={vi.fn()}
        onOpenCamera={vi.fn()}
        onRetryItem={onRetryItem}
        onDismissItem={onDismissItem}
        onClearUploaded={onClearUploaded}
      />,
    )

    expect(screen.getByText('Uploaded')).toBeInTheDocument()
    expect(screen.getByText('Validating')).toBeInTheDocument()
    expect(screen.getByText('Uploading')).toBeInTheDocument()
    expect(screen.getByText('Rejected')).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: 'Retry' }))
    expect(onRetryItem).toHaveBeenCalledWith('4')

    await user.click(screen.getByRole('button', { name: 'Dismiss netfail.jpg' }))
    expect(onDismissItem).toHaveBeenCalledWith('4')

    await user.click(screen.getByRole('button', { name: 'Clear uploaded' }))
    expect(onClearUploaded).toHaveBeenCalledTimes(1)

    rerender(
      <BatchDropZone
        queue={queue}
        disabled
        onFilesSelected={vi.fn()}
        onOpenCamera={vi.fn()}
        onRetryItem={onRetryItem}
        onDismissItem={onDismissItem}
        onClearUploaded={onClearUploaded}
      />,
    )
    expect(screen.getByRole('button', { name: 'Select images' })).toBeDisabled()
    expect(
      screen.getByRole('button', { name: 'Capture with camera' }),
    ).toBeDisabled()
    expect(screen.getByRole('button', { name: 'Retry' })).toBeDisabled()
  })
})
