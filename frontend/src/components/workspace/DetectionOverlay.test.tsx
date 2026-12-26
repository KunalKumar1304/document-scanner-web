import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import DetectionOverlay from './DetectionOverlay'

describe('DetectionOverlay', () => {
  it('renders auto-detected polygon and numbered 1..4 corners', () => {
    render(
      <DetectionOverlay
        imageWidth={800}
        imageHeight={1000}
        detection={{
          corners: [
            [100, 120],
            [700, 140],
            [680, 900],
            [90, 880],
          ],
          confidence: 0.87,
          auto_detected: true,
          is_clipped: false,
          pipeline_id: 'provisional_classical_seg_contour_v1',
          pipeline_version: '0.1.0-provisional',
          is_provisional: true,
          failure_reason: null,
        }}
      />,
    )

    const svg = screen.getByRole('img', {
      name: /detected document boundary \(87% confidence\)/i,
    })
    expect(svg).toHaveAttribute('viewBox', '0 0 800 1000')
    expect(svg).toHaveAttribute('preserveAspectRatio', 'xMidYMid meet')
    expect(screen.getByText('1')).toBeInTheDocument()
    expect(screen.getByText('4')).toBeInTheDocument()
  })

  it('renders dashed fallback label when auto_detected is false', () => {
    const { container } = render(
      <DetectionOverlay
        imageWidth={800}
        imageHeight={600}
        detection={{
          corners: [
            [40, 30],
            [760, 30],
            [760, 570],
            [40, 570],
          ],
          confidence: 0.1,
          auto_detected: false,
          is_clipped: false,
          pipeline_id: 'provisional_classical_seg_contour_v1',
          pipeline_version: '0.1.0-provisional',
          is_provisional: true,
          failure_reason: 'no_document_above_threshold',
        }}
      />,
    )

    expect(
      screen.getByRole('img', { name: /fallback document boundary/i }),
    ).toBeInTheDocument()
    expect(container.querySelector('polygon')).toHaveAttribute(
      'stroke-dasharray',
    )
  })
})
