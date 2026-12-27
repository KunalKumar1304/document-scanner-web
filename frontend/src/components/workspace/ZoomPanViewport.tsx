import { useRef, useState, type PointerEvent, type ReactNode, type WheelEvent } from 'react'
import { cn } from '../../utils/cn'

export const MIN_ZOOM = 1
export const MAX_ZOOM = 4
export const ZOOM_STEP = 0.5

export interface ZoomPanViewportProps {
  zoom: number
  panX: number
  panY: number
  onZoomChange: (zoom: number) => void
  onPanChange: (x: number, y: number) => void
  onFit: () => void
  loupeZoom?: number
  onLoupeZoomChange?: (zoom: number) => void
  showLoupeControl?: boolean
  children: ReactNode
  className?: string
}

/**
 * Responsive zoom (100%–400%), fit-to-screen, and clamped pan container
 * (SRS v1.3 F48–F50). Preserves exact SVG/image coordinate transforms.
 */
export default function ZoomPanViewport({
  zoom,
  panX,
  panY,
  onZoomChange,
  onPanChange,
  onFit,
  loupeZoom = 3,
  onLoupeZoomChange,
  showLoupeControl = false,
  children,
  className,
}: ZoomPanViewportProps) {
  const containerRef = useRef<HTMLDivElement | null>(null)
  const panOriginRef = useRef<{
    clientX: number
    clientY: number
    startX: number
    startY: number
  } | null>(null)
  const [isPanning, setIsPanning] = useState(false)

  const clampPan = (x: number, y: number, scale: number): [number, number] => {
    if (scale <= 1) {
      return [0, 0]
    }
    const rect = containerRef.current?.getBoundingClientRect()
    const maxX = rect ? rect.width * 0.45 * (scale - 1) : 400 * (scale - 1)
    const maxY = rect ? rect.height * 0.45 * (scale - 1) : 400 * (scale - 1)
    return [
      Math.max(-maxX, Math.min(maxX, x)),
      Math.max(-maxY, Math.min(maxY, y)),
    ]
  }

  const handlePointerDown = (event: PointerEvent<HTMLDivElement>) => {
    // Only pan when zoomed in and user grabs non-handle background surface.
    if (zoom <= 1 || event.button !== 0) {
      return
    }
    const target = event.target as HTMLElement | null
    if (target?.closest('[data-corner-index]')) {
      return
    }
    panOriginRef.current = {
      clientX: event.clientX,
      clientY: event.clientY,
      startX: panX,
      startY: panY,
    }
    setIsPanning(true)
    if (typeof event.currentTarget.setPointerCapture === 'function') {
      try {
        event.currentTarget.setPointerCapture(event.pointerId)
      } catch {
        // Ignore in jsdom.
      }
    }
  }

  const handlePointerMove = (event: PointerEvent<HTMLDivElement>) => {
    if (!panOriginRef.current) {
      return
    }
    const dx = event.clientX - panOriginRef.current.clientX
    const dy = event.clientY - panOriginRef.current.clientY
    const [nx, ny] = clampPan(
      panOriginRef.current.startX + dx,
      panOriginRef.current.startY + dy,
      zoom,
    )
    onPanChange(nx, ny)
  }

  const handlePointerUp = () => {
    panOriginRef.current = null
    setIsPanning(false)
  }

  const handleWheel = (event: WheelEvent<HTMLDivElement>) => {
    if (!event.ctrlKey && !event.metaKey) {
      return
    }
    event.preventDefault()
    const delta = event.deltaY < 0 ? 0.25 : -0.25
    const next = Math.min(MAX_ZOOM, Math.max(MIN_ZOOM, Math.round((zoom + delta) * 100) / 100))
    onZoomChange(next)
    if (next <= 1) {
      onPanChange(0, 0)
    } else {
      const [nx, ny] = clampPan(panX, panY, next)
      onPanChange(nx, ny)
    }
  }

  return (
    <div className={cn('space-y-2', className)}>
      <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-slate-200 bg-white px-3 py-2 text-xs dark:border-slate-800 dark:bg-slate-900">
        <div role="group" aria-label="Viewport zoom controls" className="flex items-center gap-1.5">
          <button
            type="button"
            aria-label="Zoom out"
            disabled={zoom <= MIN_ZOOM}
            onClick={() => {
              const next = Math.max(MIN_ZOOM, zoom - ZOOM_STEP)
              onZoomChange(next)
              if (next <= 1) onPanChange(0, 0)
            }}
            className="min-h-8 min-w-8 rounded border border-slate-300 bg-white px-2 font-semibold text-slate-700 hover:bg-slate-50 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-blue-600 disabled:opacity-40 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200 dark:hover:bg-slate-800"
          >
            −
          </button>
          <span
            data-testid="zoom-level"
            className="min-w-12 text-center font-mono font-medium text-slate-800 dark:text-slate-200"
          >
            {Math.round(zoom * 100)}%
          </span>
          <button
            type="button"
            aria-label="Zoom in"
            disabled={zoom >= MAX_ZOOM}
            onClick={() => onZoomChange(Math.min(MAX_ZOOM, zoom + ZOOM_STEP))}
            className="min-h-8 min-w-8 rounded border border-slate-300 bg-white px-2 font-semibold text-slate-700 hover:bg-slate-50 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-blue-600 disabled:opacity-40 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200 dark:hover:bg-slate-800"
          >
            +
          </button>
          <button
            type="button"
            onClick={onFit}
            className="min-h-8 rounded border border-slate-300 bg-white px-2.5 font-medium text-slate-700 hover:bg-slate-50 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-blue-600 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200 dark:hover:bg-slate-800"
          >
            Fit
          </button>
        </div>

        {showLoupeControl && onLoupeZoomChange && (
          <label className="flex items-center gap-1.5 text-slate-600 dark:text-slate-300">
            <span>Loupe</span>
            <select
              aria-label="Loupe magnification"
              value={loupeZoom}
              onChange={(e) => onLoupeZoomChange(Number(e.target.value))}
              className="min-h-8 rounded border border-slate-300 bg-white px-1.5 text-slate-900 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-100"
            >
              <option value={2}>2×</option>
              <option value={3}>3×</option>
              <option value={4}>4×</option>
            </select>
          </label>
        )}
      </div>

      <div
        ref={containerRef}
        onPointerDown={handlePointerDown}
        onPointerMove={handlePointerMove}
        onPointerUp={handlePointerUp}
        onPointerCancel={handlePointerUp}
        onWheel={handleWheel}
        className={cn(
          'relative overflow-hidden rounded-xl',
          zoom > 1 ? (isPanning ? 'cursor-grabbing' : 'cursor-grab') : '',
        )}
      >
        <div
          style={{
            transform: `translate3d(${panX}px, ${panY}px, 0) scale(${zoom})`,
            transformOrigin: 'center center',
          }}
          className="transition-transform duration-75 motion-reduce:transition-none"
        >
          {children}
        </div>
      </div>
    </div>
  )
}
