import { useRef, useState, type PointerEvent } from 'react'
import { cn } from '../../utils/cn'

export type CompareLayout = 'single' | 'side_by_side' | 'split'

export interface ComparisonViewProps {
  layout: CompareLayout
  beforeUrl: string
  afterUrl: string
  beforeLabel: string
  afterLabel: string
  className?: string
}

/**
 * Synchronized Side-by-Side and interactive Split-Slider before/after
 * comparison view (SRS v1.3 F43, F87).
 */
export default function ComparisonView({
  layout,
  beforeUrl,
  afterUrl,
  beforeLabel,
  afterLabel,
  className,
}: ComparisonViewProps) {
  const [splitPct, setSplitPct] = useState(50)
  const containerRef = useRef<HTMLDivElement | null>(null)
  const draggingRef = useRef(false)

  const updateSplitFromClientX = (clientX: number) => {
    const rect = containerRef.current?.getBoundingClientRect()
    if (!rect || rect.width <= 0) {
      return
    }
    const pct = ((clientX - rect.left) / rect.width) * 100
    setSplitPct(Math.max(2, Math.min(98, Math.round(pct))))
  }

  const handlePointerDown = (event: PointerEvent<HTMLDivElement>) => {
    draggingRef.current = true
    updateSplitFromClientX(event.clientX)
    if (typeof event.currentTarget.setPointerCapture === 'function') {
      try {
        event.currentTarget.setPointerCapture(event.pointerId)
      } catch {
        // Ignore in jsdom.
      }
    }
  }

  const handlePointerMove = (event: PointerEvent<HTMLDivElement>) => {
    if (!draggingRef.current) {
      return
    }
    updateSplitFromClientX(event.clientX)
  }

  const handlePointerUp = () => {
    draggingRef.current = false
  }

  if (layout === 'side_by_side') {
    return (
      <div
        data-testid="comparison-side-by-side"
        className={cn(
          'grid grid-cols-1 gap-3 rounded-xl border border-slate-300 bg-slate-100 p-3 sm:grid-cols-2 dark:border-slate-700 dark:bg-slate-800',
          className,
        )}
      >
        <figure className="space-y-1.5">
          <figcaption className="text-center text-xs font-medium text-slate-700 dark:text-slate-200">
            {beforeLabel}
          </figcaption>
          <img
            src={beforeUrl}
            alt={beforeLabel}
            className="max-h-[60vh] w-full rounded-sm object-contain shadow-sm"
          />
        </figure>
        <figure className="space-y-1.5">
          <figcaption className="text-center text-xs font-medium text-slate-700 dark:text-slate-200">
            {afterLabel}
          </figcaption>
          <img
            src={afterUrl}
            alt={afterLabel}
            className="max-h-[60vh] w-full rounded-sm object-contain shadow-sm"
          />
        </figure>
      </div>
    )
  }

  if (layout === 'split') {
    return (
      <div className={cn('space-y-2 select-none', className)}>
        <div
          ref={containerRef}
          data-testid="comparison-split"
          onPointerDown={handlePointerDown}
          onPointerMove={handlePointerMove}
          onPointerUp={handlePointerUp}
          onPointerCancel={handlePointerUp}
          style={{ touchAction: 'none' }}
          className="relative flex min-h-72 cursor-ew-resize items-center justify-center overflow-hidden rounded-xl border border-slate-300 bg-slate-100 p-4 sm:min-h-[380px] dark:border-slate-700 dark:bg-slate-800"
        >
          <div className="relative max-w-full">
            {/* After image (base layer) */}
            <img
              src={afterUrl}
              alt={afterLabel}
              draggable={false}
              className="block max-h-[65vh] w-auto max-w-full rounded-sm object-contain shadow-md"
            />
            {/* Before image clipped to left side */}
            <div
              style={{ clipPath: `inset(0 ${100 - splitPct}% 0 0)` }}
              className="pointer-events-none absolute inset-0"
            >
              <img
                src={beforeUrl}
                alt={beforeLabel}
                draggable={false}
                className="block h-full w-full rounded-sm object-contain"
              />
            </div>
            {/* Divider line */}
            <div
              aria-hidden="true"
              style={{ left: `${splitPct}%` }}
              className="pointer-events-none absolute inset-y-0 -translate-x-1/2 border-l-2 border-blue-500 shadow"
            >
              <div className="absolute top-1/2 left-1/2 -translate-x-1/2 -translate-y-1/2 rounded-full border border-white bg-blue-600 px-1.5 py-0.5 text-[10px] font-bold text-white shadow">
                ⇔
              </div>
            </div>
          </div>

          <span className="pointer-events-none absolute top-2 left-2 rounded bg-slate-900/75 px-2 py-0.5 text-[11px] font-medium text-white">
            {beforeLabel}
          </span>
          <span className="pointer-events-none absolute top-2 right-2 rounded bg-blue-700/85 px-2 py-0.5 text-[11px] font-medium text-white">
            {afterLabel}
          </span>
        </div>

        <label className="flex items-center gap-3 text-xs text-slate-600 dark:text-slate-300">
          <span>Split</span>
          <input
            type="range"
            aria-label="Before and after comparison split position"
            min={2}
            max={98}
            value={splitPct}
            onChange={(e) => setSplitPct(Number(e.target.value))}
            className="w-full accent-blue-600"
          />
          <span className="min-w-10 text-right font-mono">{splitPct}%</span>
        </label>
      </div>
    )
  }

  return null
}
