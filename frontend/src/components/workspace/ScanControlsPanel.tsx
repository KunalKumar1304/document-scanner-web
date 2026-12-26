import { useState } from 'react'
import { buildExportDownloadUrl } from '../../services/api'
import {
  ENHANCE_MODES,
  EXPORT_FORMATS,
  PDF_PAGE_SIZES,
  type DetectResponse,
  type EnhanceMode,
  type EnhanceRequest,
  type EnhanceResponse,
  type ExportFormat,
  type ExportResponse,
  type PdfPageSize,
  type ScanResponse,
} from '../../types/api'
import type {
  ExportOptions,
  PreviewMode,
  ScannerPhase,
} from '../../hooks/useDocumentScanner'
import { cn } from '../../utils/cn'
import Button from '../ui/Button'
import Card from '../ui/Card'
import StatusBadge from '../ui/StatusBadge'

export interface ScanControlsPanelProps {
  sessionId: string
  phase: ScannerPhase
  isBusy: boolean
  detection: DetectResponse | null
  scan: ScanResponse | null
  enhancement: EnhanceResponse | null
  lastExport: ExportResponse | null
  previewMode: PreviewMode
  onPreviewModeChange: (mode: PreviewMode) => void
  onApplyEnhancement: (request: EnhanceRequest) => void
  onExport: (options: ExportOptions) => void
}

const MODE_LABELS: Record<EnhanceMode, string> = {
  original: 'Original',
  colour: 'Colour',
  grayscale: 'Grayscale',
  otsu: 'Otsu',
}

const FORMAT_LABELS: Record<ExportFormat, string> = {
  jpeg: 'JPEG',
  png: 'PNG',
  pdf: 'PDF',
}

const PAGE_SIZE_LABELS: Record<PdfPageSize, string> = {
  auto: 'Auto',
  a4: 'A4',
  letter: 'Letter',
}

export default function ScanControlsPanel({
  sessionId,
  phase,
  isBusy,
  detection,
  scan,
  enhancement,
  lastExport,
  previewMode,
  onPreviewModeChange,
  onApplyEnhancement,
  onExport,
}: ScanControlsPanelProps) {
  const [mode, setMode] = useState<EnhanceMode>('original')
  const [brightness, setBrightness] = useState(0)
  const [contrast, setContrast] = useState(1)
  const [sharpen, setSharpen] = useState(0)

  const [exportFormat, setExportFormat] = useState<ExportFormat>('pdf')
  const [pdfPageSize, setPdfPageSize] = useState<PdfPageSize>('auto')
  const [quality, setQuality] = useState(90)
  const [filename, setFilename] = useState('')

  const handleResetEnhancement = () => {
    setMode('original')
    setBrightness(0)
    setContrast(1)
    setSharpen(0)
  }

  return (
    <Card className="space-y-4">
      <div className="flex items-center justify-between gap-2">
        <h2 className="text-sm font-semibold text-slate-900 dark:text-slate-100">
          Scan &amp; Enhancement
        </h2>
        {detection && (
          <StatusBadge
            tone={detection.auto_detected ? 'connected' : 'not_ready'}
            label={
              detection.auto_detected
                ? `${Math.round(detection.confidence * 100)}% conf.`
                : 'Fallback'
            }
          />
        )}
      </div>

      {detection && (
        <p className="text-xs text-slate-600 dark:text-slate-300">
          Detector: <span className="font-mono">{detection.pipeline_version}</span>
          {detection.is_provisional && ' (provisional baseline)'}
        </p>
      )}

      {/* Preview switcher */}
      <div className="space-y-1.5">
        <span className="block text-xs font-medium text-slate-700 dark:text-slate-300">
          Preview
        </span>
        <div
          role="group"
          aria-label="Preview variant selection"
          className="grid grid-cols-3 gap-1.5"
        >
          {(
            [
              ['original', 'Original', false],
              ['warped', 'Warped', !scan],
              ['enhanced', 'Enhanced', !enhancement],
            ] as const
          ).map(([value, label, unavailable]) => (
            <button
              key={value}
              type="button"
              disabled={unavailable}
              aria-pressed={previewMode === value}
              onClick={() => onPreviewModeChange(value)}
              className={cn(
                'min-h-11 rounded-lg border px-2 text-xs font-medium transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-blue-600 disabled:cursor-not-allowed disabled:opacity-40 dark:focus-visible:outline-blue-400',
                previewMode === value
                  ? 'border-blue-600 bg-blue-600 text-white dark:border-blue-500 dark:bg-blue-500'
                  : 'border-slate-300 bg-white text-slate-700 hover:bg-slate-50 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200 dark:hover:bg-slate-800',
              )}
            >
              {label}
            </button>
          ))}
        </div>
      </div>

      {/* Enhancement controls */}
      <div className="space-y-3 border-t border-slate-200 pt-3 dark:border-slate-800">
        <div className="flex items-center justify-between">
          <span className="text-xs font-medium text-slate-700 dark:text-slate-300">
            Enhancement mode
          </span>
          <button
            type="button"
            onClick={handleResetEnhancement}
            disabled={isBusy}
            className="text-xs font-medium text-blue-600 hover:underline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-blue-600 disabled:opacity-40 dark:text-blue-400"
          >
            Reset
          </button>
        </div>

        <div
          role="group"
          aria-label="Enhancement mode"
          className="grid grid-cols-2 gap-1.5"
        >
          {ENHANCE_MODES.map((m) => (
            <button
              key={m}
              type="button"
              disabled={!scan || isBusy}
              aria-pressed={mode === m}
              onClick={() => setMode(m)}
              className={cn(
                'min-h-11 rounded-lg border px-2 text-xs font-medium transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-blue-600 disabled:cursor-not-allowed disabled:opacity-40 dark:focus-visible:outline-blue-400',
                mode === m
                  ? 'border-blue-600 bg-blue-50 text-blue-700 dark:border-blue-400 dark:bg-blue-950/60 dark:text-blue-300'
                  : 'border-slate-300 bg-white text-slate-700 hover:bg-slate-50 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200 dark:hover:bg-slate-800',
              )}
            >
              {MODE_LABELS[m]}
            </button>
          ))}
        </div>

        <div className="space-y-2 text-xs">
          <label className="block space-y-1">
            <span className="flex justify-between text-slate-700 dark:text-slate-300">
              <span>Brightness</span>
              <span className="font-mono">{brightness}</span>
            </span>
            <input
              type="range"
              min={-100}
              max={100}
              step={5}
              value={brightness}
              disabled={!scan || isBusy}
              onChange={(e) => setBrightness(Number(e.target.value))}
              className="w-full accent-blue-600 disabled:opacity-40"
            />
          </label>

          <label className="block space-y-1">
            <span className="flex justify-between text-slate-700 dark:text-slate-300">
              <span>Contrast</span>
              <span className="font-mono">{contrast.toFixed(1)}×</span>
            </span>
            <input
              type="range"
              min={0.5}
              max={2.5}
              step={0.1}
              value={contrast}
              disabled={!scan || isBusy}
              onChange={(e) => setContrast(Number(e.target.value))}
              className="w-full accent-blue-600 disabled:opacity-40"
            />
          </label>

          <label className="block space-y-1">
            <span className="flex justify-between text-slate-700 dark:text-slate-300">
              <span>Sharpening</span>
              <span className="font-mono">{sharpen.toFixed(1)}</span>
            </span>
            <input
              type="range"
              min={0}
              max={2}
              step={0.1}
              value={sharpen}
              disabled={!scan || isBusy || mode === 'otsu'}
              onChange={(e) => setSharpen(Number(e.target.value))}
              className="w-full accent-blue-600 disabled:opacity-40"
            />
          </label>
        </div>

        <Button
          variant="secondary"
          size="md"
          isLoading={phase === 'enhancing'}
          loadingLabel="Applying…"
          disabled={!scan || isBusy}
          onClick={() =>
            onApplyEnhancement({
              mode,
              brightness,
              contrast,
              sharpen: mode === 'otsu' ? 0 : sharpen,
            })
          }
          className="w-full"
        >
          Apply enhancement
        </Button>

        <p className="text-[11px] leading-snug text-slate-600 dark:text-slate-400">
          Reset restores control values only; click Apply enhancement to
          regenerate the enhanced preview.
        </p>
      </div>

      {/* Export controls */}
      <div className="space-y-3 border-t border-slate-200 pt-3 dark:border-slate-800">
        <span className="block text-xs font-medium text-slate-700 dark:text-slate-300">
          Export &amp; download
        </span>

        <div className="grid grid-cols-2 gap-2 text-xs">
          <label className="block space-y-1">
            <span className="text-slate-600 dark:text-slate-400">Format</span>
            <select
              value={exportFormat}
              disabled={!scan || isBusy}
              onChange={(e) => setExportFormat(e.target.value as ExportFormat)}
              className="min-h-11 w-full rounded-lg border border-slate-300 bg-white px-2 text-slate-900 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-blue-600 disabled:opacity-40 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-100"
            >
              {EXPORT_FORMATS.map((f) => (
                <option key={f} value={f}>
                  {FORMAT_LABELS[f]}
                </option>
              ))}
            </select>
          </label>

          {exportFormat === 'pdf' ? (
            <label className="block space-y-1">
              <span className="text-slate-600 dark:text-slate-400">
                Page size
              </span>
              <select
                value={pdfPageSize}
                disabled={!scan || isBusy}
                onChange={(e) => setPdfPageSize(e.target.value as PdfPageSize)}
                className="min-h-11 w-full rounded-lg border border-slate-300 bg-white px-2 text-slate-900 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-blue-600 disabled:opacity-40 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-100"
              >
                {PDF_PAGE_SIZES.map((s) => (
                  <option key={s} value={s}>
                    {PAGE_SIZE_LABELS[s]}
                  </option>
                ))}
              </select>
            </label>
          ) : exportFormat === 'jpeg' ? (
            <label className="block space-y-1">
              <span className="text-slate-600 dark:text-slate-400">
                Quality ({quality})
              </span>
              <input
                type="number"
                min={10}
                max={100}
                value={quality}
                disabled={!scan || isBusy}
                onChange={(e) =>
                  setQuality(
                    Math.min(100, Math.max(10, Number(e.target.value) || 90)),
                  )
                }
                className="min-h-11 w-full rounded-lg border border-slate-300 bg-white px-2 text-slate-900 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-blue-600 disabled:opacity-40 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-100"
              />
            </label>
          ) : (
            <div />
          )}
        </div>

        <label className="block space-y-1 text-xs">
          <span className="text-slate-600 dark:text-slate-400">
            Filename (optional)
          </span>
          <input
            type="text"
            maxLength={100}
            value={filename}
            disabled={!scan || isBusy}
            placeholder="scanned_document"
            onChange={(e) => setFilename(e.target.value)}
            className="min-h-11 w-full rounded-lg border border-slate-300 bg-white px-3 text-slate-900 placeholder:text-slate-400 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-blue-600 disabled:opacity-40 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-100"
          />
        </label>

        <Button
          variant="primary"
          size="md"
          isLoading={phase === 'exporting'}
          loadingLabel="Exporting…"
          disabled={!scan || isBusy}
          onClick={() =>
            onExport({
              format: exportFormat,
              quality,
              pdfPageSize,
              filename,
            })
          }
          className="w-full"
        >
          Export &amp; download
        </Button>

        {lastExport && (
          <p className="text-xs text-slate-600 dark:text-slate-300">
            Ready:{' '}
            <a
              href={buildExportDownloadUrl(sessionId, lastExport.export_id)}
              download={lastExport.filename}
              className="font-medium text-blue-600 underline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-blue-600 dark:text-blue-400"
            >
              {lastExport.filename}
            </a>{' '}
            ({Math.max(1, Math.round(lastExport.size_bytes / 1024))} KB)
          </p>
        )}
      </div>
    </Card>
  )
}
