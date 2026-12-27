import { useState } from 'react'
import type { CornerPoint } from '../../types/api'
import { clampCorner, nudgeCorner, validateQuad } from '../../utils/geometry'
import Button from '../ui/Button'
import Card from '../ui/Card'

const CORNER_NAMES = ['TL', 'TR', 'BR', 'BL'] as const
const NUDGE_STEPS = [1, 5, 20] as const

export interface CornerInspectorProps {
  corners: CornerPoint[]
  imageWidth: number
  imageHeight: number
  activeCornerIndex: number
  canUndo: boolean
  canRedo: boolean
  isBusy: boolean
  isUpdating: boolean
  onSelectCorner: (index: number) => void
  onCornersChange: (corners: CornerPoint[], pushHistory?: boolean) => void
  onUndo: () => void
  onRedo: () => void
  onResetAuto: () => void
  onResetFullFrame: () => void
  onResetInset: () => void
  onCommit: () => void
}

/**
 * Numeric coordinate inspector with 1/5/20 px nudges, undo/redo, reset,
 * and strict F102 convexity validation (SRS v1.3 F45, F47, F51, F54).
 */
export default function CornerInspector({
  corners,
  imageWidth,
  imageHeight,
  activeCornerIndex,
  canUndo,
  canRedo,
  isBusy,
  isUpdating,
  onSelectCorner,
  onCornersChange,
  onUndo,
  onRedo,
  onResetAuto,
  onResetFullFrame,
  onResetInset,
  onCommit,
}: CornerInspectorProps) {
  const [nudgeStep, setNudgeStep] = useState<number>(5)
  const validation = validateQuad(corners, imageWidth, imageHeight)

  const handleCoordChange = (index: number, axis: 0 | 1, rawValue: string) => {
    const parsed = Number(rawValue)
    if (!Number.isFinite(parsed)) {
      return
    }
    const next = corners.map((pt, i) => {
      if (i !== index) return pt
      const updated: CornerPoint = axis === 0 ? [parsed, pt[1]] : [pt[0], parsed]
      return clampCorner(updated, imageWidth, imageHeight)
    })
    onCornersChange(next, true)
  }

  const handleNudge = (dx: number, dy: number) => {
    onCornersChange(
      nudgeCorner(corners, activeCornerIndex, dx, dy, imageWidth, imageHeight),
      true,
    )
  }

  return (
    <Card className="space-y-3">
      <div className="flex items-center justify-between gap-2">
        <h3 className="text-xs font-semibold uppercase tracking-wide text-slate-700 dark:text-slate-200">
          Manual Corners
        </h3>
        <div className="flex items-center gap-1">
          <button
            type="button"
            disabled={!canUndo || isBusy}
            onClick={onUndo}
            className="rounded border border-slate-300 px-2 py-1 text-[11px] font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-40 dark:border-slate-700 dark:text-slate-200 dark:hover:bg-slate-800"
          >
            Undo
          </button>
          <button
            type="button"
            disabled={!canRedo || isBusy}
            onClick={onRedo}
            className="rounded border border-slate-300 px-2 py-1 text-[11px] font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-40 dark:border-slate-700 dark:text-slate-200 dark:hover:bg-slate-800"
          >
            Redo
          </button>
        </div>
      </div>

      <div className="grid grid-cols-2 gap-2 text-xs">
        {corners.map(([x, y], index) => {
          const isSelected = activeCornerIndex === index
          return (
            <div
              key={CORNER_NAMES[index]}
              onClick={() => onSelectCorner(index)}
              className={`rounded-lg border p-2 ${
                isSelected
                  ? 'border-blue-600 bg-blue-50/50 dark:border-blue-400 dark:bg-blue-950/30'
                  : 'border-slate-200 dark:border-slate-700'
              }`}
            >
              <div className="mb-1 flex items-center justify-between">
                <span className="font-semibold text-slate-800 dark:text-slate-100">
                  {index + 1}: {CORNER_NAMES[index]}
                </span>
              </div>
              <div className="grid grid-cols-2 gap-1">
                <label className="space-y-0.5">
                  <span className="text-[10px] text-slate-500 dark:text-slate-400">
                    X
                  </span>
                  <input
                    type="number"
                    aria-label={`${CORNER_NAMES[index]} X coordinate`}
                    min={0}
                    max={Math.max(0, imageWidth - 1)}
                    value={Math.round(x)}
                    disabled={isBusy}
                    onChange={(e) => handleCoordChange(index, 0, e.target.value)}
                    className="w-full rounded border border-slate-300 bg-white px-1.5 py-1 font-mono text-xs text-slate-900 dark:border-slate-600 dark:bg-slate-900 dark:text-slate-100"
                  />
                </label>
                <label className="space-y-0.5">
                  <span className="text-[10px] text-slate-500 dark:text-slate-400">
                    Y
                  </span>
                  <input
                    type="number"
                    aria-label={`${CORNER_NAMES[index]} Y coordinate`}
                    min={0}
                    max={Math.max(0, imageHeight - 1)}
                    value={Math.round(y)}
                    disabled={isBusy}
                    onChange={(e) => handleCoordChange(index, 1, e.target.value)}
                    className="w-full rounded border border-slate-300 bg-white px-1.5 py-1 font-mono text-xs text-slate-900 dark:border-slate-600 dark:bg-slate-900 dark:text-slate-100"
                  />
                </label>
              </div>
            </div>
          )
        })}
      </div>

      {/* Nudge controls */}
      <div className="space-y-1.5 border-t border-slate-200 pt-2 text-xs dark:border-slate-800">
        <div className="flex items-center justify-between">
          <span className="text-slate-600 dark:text-slate-400">
            Nudge {CORNER_NAMES[activeCornerIndex]}
          </span>
          <div role="group" aria-label="Nudge step" className="flex gap-1">
            {NUDGE_STEPS.map((s) => (
              <button
                key={s}
                type="button"
                aria-pressed={nudgeStep === s}
                onClick={() => setNudgeStep(s)}
                className={`rounded border px-1.5 py-0.5 text-[11px] font-medium ${
                  nudgeStep === s
                    ? 'border-blue-600 bg-blue-600 text-white'
                    : 'border-slate-300 text-slate-700 dark:border-slate-700 dark:text-slate-300'
                }`}
              >
                {s}px
              </button>
            ))}
          </div>
        </div>
        <div className="grid grid-cols-4 gap-1">
          <button
            type="button"
            disabled={isBusy}
            aria-label="Nudge left"
            onClick={() => handleNudge(-nudgeStep, 0)}
            className="min-h-8 rounded border border-slate-300 bg-white font-medium hover:bg-slate-50 disabled:opacity-40 dark:border-slate-700 dark:bg-slate-900 dark:hover:bg-slate-800"
          >
            ←
          </button>
          <button
            type="button"
            disabled={isBusy}
            aria-label="Nudge up"
            onClick={() => handleNudge(0, -nudgeStep)}
            className="min-h-8 rounded border border-slate-300 bg-white font-medium hover:bg-slate-50 disabled:opacity-40 dark:border-slate-700 dark:bg-slate-900 dark:hover:bg-slate-800"
          >
            ↑
          </button>
          <button
            type="button"
            disabled={isBusy}
            aria-label="Nudge down"
            onClick={() => handleNudge(0, nudgeStep)}
            className="min-h-8 rounded border border-slate-300 bg-white font-medium hover:bg-slate-50 disabled:opacity-40 dark:border-slate-700 dark:bg-slate-900 dark:hover:bg-slate-800"
          >
            ↓
          </button>
          <button
            type="button"
            disabled={isBusy}
            aria-label="Nudge right"
            onClick={() => handleNudge(nudgeStep, 0)}
            className="min-h-8 rounded border border-slate-300 bg-white font-medium hover:bg-slate-50 disabled:opacity-40 dark:border-slate-700 dark:bg-slate-900 dark:hover:bg-slate-800"
          >
            →
          </button>
        </div>
      </div>

      {/* Reset helpers */}
      <div className="flex flex-wrap gap-1.5 text-[11px]">
        <button
          type="button"
          disabled={isBusy}
          onClick={onResetAuto}
          className="rounded border border-slate-300 px-2 py-1 font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-40 dark:border-slate-700 dark:text-slate-200 dark:hover:bg-slate-800"
        >
          Reset to auto
        </button>
        <button
          type="button"
          disabled={isBusy}
          onClick={onResetFullFrame}
          className="rounded border border-slate-300 px-2 py-1 font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-40 dark:border-slate-700 dark:text-slate-200 dark:hover:bg-slate-800"
        >
          Full frame
        </button>
        <button
          type="button"
          disabled={isBusy}
          onClick={onResetInset}
          className="rounded border border-slate-300 px-2 py-1 font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-40 dark:border-slate-700 dark:text-slate-200 dark:hover:bg-slate-800"
        >
          10% inset
        </button>
      </div>

      {!validation.valid && (
        <p role="alert" className="text-xs font-medium text-red-600 dark:text-red-400">
          {validation.reason}
        </p>
      )}

      <Button
        variant="secondary"
        size="sm"
        isLoading={isUpdating}
        loadingLabel="Saving…"
        disabled={isBusy || !validation.valid}
        onClick={onCommit}
        className="w-full"
      >
        Save corners
      </Button>
    </Card>
  )
}
