import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { UploadedDocumentImage } from '../../types/api'
import ImagePreview from './ImagePreview'

const SAMPLE_IMAGE: UploadedDocumentImage = {
  imageId: 'img-1',
  sessionId: 'sess-1',
  width: 1200,
  height: 1600,
  format: 'PNG',
  previewUrl: '/api/v1/sessions/sess-1/images/img-1',
  fileName: 'receipt.png',
  sizeBytes: 2048,
  uploadedAt: '2026-12-25T10:00:00.000Z',
}

describe('ImagePreview', () => {
  afterEach(() => {
    cleanup()
  })

  it('shows a centered loading spinner and hides the image until loaded', () => {
    render(
      <ImagePreview
        image={SAMPLE_IMAGE}
        localPreviewUrl="blob:mock-1"
        onPreviewError={vi.fn()}
      />,
    )

    expect(screen.getByText('Loading image preview')).toBeInTheDocument()
    const img = screen.getByRole('img', {
      name: 'Preview of uploaded document image receipt.png (1200 × 1600 px, PNG)',
    })
    expect(img).toHaveClass('opacity-0')
    expect(img).toHaveAttribute('src', 'blob:mock-1')

    fireEvent.load(img)
    expect(
      screen.queryByText('Loading image preview'),
    ).not.toBeInTheDocument()
    expect(img).toHaveClass('opacity-100')
  })

  it('falls back to backend previewUrl when localPreviewUrl is null', () => {
    render(
      <ImagePreview
        image={SAMPLE_IMAGE}
        localPreviewUrl={null}
        onPreviewError={vi.fn()}
      />,
    )

    const img = screen.getByRole('img')
    expect(img).toHaveAttribute(
      'src',
      '/api/v1/sessions/sess-1/images/img-1',
    )
  })

  it('displays metadata, overlaySlot, and non-destructive replacing status', () => {
    render(
      <ImagePreview
        image={SAMPLE_IMAGE}
        localPreviewUrl={null}
        isReplacing
        overlaySlot={<div data-testid="future-overlay">Overlay</div>}
        onPreviewError={vi.fn()}
      />,
    )

    expect(screen.getByText('receipt.png')).toBeInTheDocument()
    expect(screen.getByText('1200 × 1600 px')).toBeInTheDocument()
    expect(screen.getByText('PNG')).toBeInTheDocument()
    expect(screen.getByText('2.0 KB')).toBeInTheDocument()
    // L-S3-01: overlaySlot remains hidden while image is still loading.
    expect(screen.queryByTestId('future-overlay')).not.toBeInTheDocument()
    fireEvent.load(screen.getByRole('img'))
    expect(screen.getByTestId('future-overlay')).toBeInTheDocument()
    expect(screen.getByRole('status')).toHaveTextContent(
      'Uploading replacement… current image stays active.',
    )
  })

  it('updates alt text with accurate variant label and dimensions (L-S4-01)', () => {
    render(
      <ImagePreview
        image={{ ...SAMPLE_IMAGE, width: 680, height: 939 }}
        localPreviewUrl={null}
        variantLabel="Enhanced scan"
        onPreviewError={vi.fn()}
      />,
    )

    expect(
      screen.getByRole('img', {
        name: 'Enhanced scan preview of document image receipt.png (680 × 939 px)',
      }),
    ).toBeInTheDocument()
  })

  it('renders a non-alert placeholder on load error and delegates alert ownership upward', () => {
    const onPreviewError = vi.fn()
    render(
      <ImagePreview
        image={SAMPLE_IMAGE}
        localPreviewUrl={null}
        onPreviewError={onPreviewError}
      />,
    )

    const img = screen.getByRole('img')
    fireEvent.error(img)

    expect(onPreviewError).toHaveBeenCalledTimes(1)
    expect(onPreviewError).toHaveBeenCalledWith('img-1')
    expect(
      screen.getByText('Image preview could not be loaded.'),
    ).toBeInTheDocument()
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
  })
})
