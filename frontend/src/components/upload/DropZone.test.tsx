import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import DropZone from './DropZone'

function createDataTransfer(files: File[], types: string[] = ['Files']) {
  return {
    dataTransfer: {
      files,
      types,
      dropEffect: 'none',
    },
  }
}

describe('DropZone', () => {
  afterEach(() => {
    cleanup()
  })

  it('renders format guidance and F01 PARTIAL disclosure without claiming BMP/TIFF support', () => {
    render(<DropZone onFileSelected={vi.fn()} />)

    expect(
      screen.getByRole('button', { name: 'Select image' }),
    ).toBeInTheDocument()
    const acceptedLine = screen.getByText(/Accepted formats:/i)
    expect(acceptedLine).toHaveTextContent('JPEG')
    expect(acceptedLine).toHaveTextContent('PNG')
    expect(acceptedLine).toHaveTextContent('WEBP')
    expect(acceptedLine).toHaveTextContent('25.0 MB')
    expect(
      screen.getByText(/SRS v1\.3 F01: PARTIAL/i),
    ).toBeInTheDocument()
    expect(
      screen.getByText(/BMP and TIFF are not currently supported/i),
    ).toBeInTheDocument()
  })

  it('allows keyboard-operable file selection via the hidden file input', async () => {
    const user = userEvent.setup()
    const onFileSelected = vi.fn()
    render(<DropZone onFileSelected={onFileSelected} />)

    const file = new File([new Uint8Array([1, 2, 3])], 'scan.jpg', {
      type: 'image/jpeg',
    })
    const input = screen.getByLabelText('Choose document image file')
    await user.upload(input, file)

    expect(onFileSelected).toHaveBeenCalledTimes(1)
    expect(onFileSelected).toHaveBeenCalledWith(file)
  })

  it('tracks nested dragenter/dragleave depth without flickering', () => {
    render(<DropZone onFileSelected={vi.fn()} />)

    const dropHeading = screen.getByRole('heading', {
      name: 'Upload a document image',
    })
    const zone = dropHeading.parentElement as HTMLDivElement
    const file = new File([new Uint8Array([1])], 'doc.png', {
      type: 'image/png',
    })
    const transfer = createDataTransfer([file])

    fireEvent.dragEnter(zone, transfer)
    expect(zone).toHaveAttribute('data-drag-active', 'true')
    expect(
      screen.getByRole('heading', { name: 'Drop image to upload' }),
    ).toBeInTheDocument()

    // Nested child enter then leave should keep drop zone active.
    fireEvent.dragEnter(dropHeading, transfer)
    fireEvent.dragLeave(dropHeading, transfer)
    expect(zone).toHaveAttribute('data-drag-active', 'true')

    // Leaving outer zone returns depth to zero.
    fireEvent.dragLeave(zone, transfer)
    expect(zone).not.toHaveAttribute('data-drag-active')
  })

  it('ignores non-file drag and drop operations', () => {
    const onFileSelected = vi.fn()
    render(<DropZone onFileSelected={onFileSelected} />)

    const zone = screen.getByRole('heading', {
      name: 'Upload a document image',
    }).parentElement as HTMLDivElement
    const nonFileTransfer = createDataTransfer([], ['text/plain'])

    fireEvent.dragEnter(zone, nonFileTransfer)
    expect(zone).not.toHaveAttribute('data-drag-active')

    fireEvent.drop(zone, nonFileTransfer)
    expect(onFileSelected).not.toHaveBeenCalled()
  })

  it('forwards a dropped file and resets drag state', () => {
    const onFileSelected = vi.fn()
    render(<DropZone onFileSelected={onFileSelected} />)

    const zone = screen.getByRole('heading', {
      name: 'Upload a document image',
    }).parentElement as HTMLDivElement
    const file = new File([new Uint8Array([9, 8, 7])], 'page.webp', {
      type: 'image/webp',
    })
    const transfer = createDataTransfer([file])

    fireEvent.dragEnter(zone, transfer)
    fireEvent.drop(zone, transfer)

    expect(zone).not.toHaveAttribute('data-drag-active')
    expect(onFileSelected).toHaveBeenCalledTimes(1)
    expect(onFileSelected).toHaveBeenCalledWith(file)
  })

  it('renders inline warning and dismissible error alerts', async () => {
    const user = userEvent.setup()
    const onDismissError = vi.fn()
    render(
      <DropZone
        onFileSelected={vi.fn()}
        validationWarning="File type metadata was empty."
        error={{
          title: 'Invalid File',
          message: 'BMP format is not supported.',
          recoveryHint: 'Select a JPEG, PNG, or WEBP image.',
          retryable: false,
          actionType: 'choose_file',
          correlationId: null,
          code: 'unsupported_extension',
        }}
        onDismissError={onDismissError}
      />,
    )

    expect(screen.getByText('File type metadata was empty.')).toBeInTheDocument()
    expect(screen.getByText('BMP format is not supported.')).toBeInTheDocument()
    expect(screen.getAllByRole('alert')).toHaveLength(2)

    await user.click(screen.getByRole('button', { name: 'Dismiss Invalid File' }))
    expect(onDismissError).toHaveBeenCalledTimes(1)
  })
})
