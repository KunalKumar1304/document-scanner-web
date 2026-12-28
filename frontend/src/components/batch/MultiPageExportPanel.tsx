import { useLayoutEffect, useMemo, useRef, useState } from 'react'
import { buildExportDownloadUrl, exportMultipage } from '../../services/api'
import {
  EXPORT_DPI_OPTIONS,
  EXPORT_FIT_MODES,
  EXPORT_QUALITY_TIERS,
  EXTENDED_PDF_PAGE_SIZES,
  MULTIPAGE_EXPORT_FORMATS,
  PDF_COMPRESSIONS,
  ZIP_ITEM_FORMATS,
  type BatchStatusResponse,
  type ExportDpi,
  type ExportFitMode,
  type ExportQualityTier,
  type ExtendedPdfPageSize,
  type MultipageExportFormat,
  type MultipageExportRequest,
  type MultipageExportResponse,
  type PageResponse,
  type PdfCompression,
  type ZipItemFormat,
} from '../../types/api'
import {
  mapApiErrorToUserMessage,
  shouldSuppressError,
  type UserErrorMessage,
} from '../../utils/errorMessages'
import { formatFileSize } from '../../utils/validation'
import Alert from '../ui/Alert'
import Button from '../ui/Button'
import Card from '../ui/Card'

export type ExportSourceMode = 'all_pages' | 'selected_pages' | 'batch_completed'

export interface MultiPageExportPanelProps {
  sessionId: string | null
  pages: PageResponse[]
  selectedPageIds: string[]
  activeBatch: BatchStatusResponse | null
  disabled?: boolean
}

const QUALITY_TIER_VALUES: Record<ExportQualityTier, number> = {
  compact: 60,
  balanced: 82,
  archival: 95,
}

const PAGE_SIZE_LABELS: Record<ExtendedPdfPageSize, string> = {
  original: 'Original',
  auto: 'Auto',
  a4: 'A4',
  letter: 'Letter',
  id_card: 'ID Card',
}

const FIT_MODE_LABELS: Record<ExportFitMode, string> = {
  contain: 'Contain',
  cover: 'Cover',
  stretch: 'Stretch',
}

const WINDOWS_RESERVED = new Set([
  'CON',
  'PRN',
  'AUX',
  'NUL',
  'COM1',
  'COM2',
  'COM3',
  'COM4',
  'COM5',
  'COM6',
  'COM7',
  'COM8',
  'COM9',
  'LPT1',
  'LPT2',
  'LPT3',
  'LPT4',
  'LPT5',
  'LPT6',
  'LPT7',
  'LPT8',
  'LPT9',
])

const NAMING_PATTERN_PRESETS = [
  { label: 'Prefix + 3-digit index', value: '{prefix}_{index:03d}' },
  { label: 'Prefix + Date + Index', value: '{prefix}_{date}_{index:03d}' },
  { label: 'Index only', value: '{index:03d}' },
] as const

function stripUnsafeChars(value: string): string {
  const blocked = new Set(['<', '>', ':', '"', '|', '?', '*'])
  let out = ''
  for (let i = 0; i < value.length; i += 1) {
    const code = value.charCodeAt(i)
    const ch = value[i]
    if (code >= 0x20 && code !== 0x7f && !blocked.has(ch)) {
      out += ch
    }
  }
  return out
}

function previewSanitizeStem(raw: string): string {
  if (!raw.trim()) return 'scanned_document'
  let name = raw.replaceAll('\\', '/').split('/').pop() ?? ''
  name = stripUnsafeChars(name).trim()
  for (const ext of ['.jpg', '.jpeg', '.png', '.pdf', '.zip']) {
    if (name.toLowerCase().endsWith(ext)) {
      name = name.slice(0, -ext.length)
      break
    }
  }
  name = name
    .replace(/[^A-Za-z0-9._ -]+/g, '_')
    .replace(/[. ]+$/, '')
    .replace(/^[. ]+/, '')
    .replace(/\s+/g, '_')
    .replace(/^_+|_+$/g, '')
    .replace(/\.\./g, '_')
  const baseName = name.split('.')[0].replace(/ +$/, '').toUpperCase()
  if (!name || WINDOWS_RESERVED.has(baseName)) {
    return 'scanned_document'
  }
  return name.slice(0, 80)
}

function buildZipEntryPreview(
  pattern: string,
  prefix: string,
  itemFormat: ZipItemFormat,
): string {
  const safePrefix = previewSanitizeStem(prefix)
  const today = new Date().toISOString().slice(0, 10).replaceAll('-', '')
  const ext = itemFormat === 'jpeg' ? '.jpg' : `.${itemFormat}`
  const rendered = pattern
    .replaceAll('{prefix}', safePrefix)
    .replaceAll('{date}', today)
    .replaceAll('{index:03d}', '001')
    .replaceAll('{index}', '1')
  return `${previewSanitizeStem(rendered)}${ext}`
}

export default function MultiPageExportPanel({
  sessionId,
  pages,
  selectedPageIds,
  activeBatch,
  disabled = false,
}: MultiPageExportPanelProps) {
  const [format, setFormat] = useState<MultipageExportFormat>('pdf')
  const [itemFormat, setItemFormat] = useState<ZipItemFormat>('jpeg')
  const [sourceMode, setSourceMode] = useState<ExportSourceMode>('all_pages')
  const [qualityTier, setQualityTier] = useState<ExportQualityTier>('balanced')
  const [useCustomQuality, setUseCustomQuality] = useState(false)
  const [customQuality, setCustomQuality] = useState(82)
  const [dpi, setDpi] = useState<ExportDpi>(150)
  const [pdfPageSize, setPdfPageSize] = useState<ExtendedPdfPageSize>('a4')
  const [fitMode, setFitMode] = useState<ExportFitMode>('contain')
  const [compression, setCompression] = useState<PdfCompression>('jpeg')
  const [pngCompressLevel, setPngCompressLevel] = useState(6)
  const [filenamePrefix, setFilenamePrefix] = useState('scanned_document')
  const [namingPattern, setNamingPattern] = useState('{prefix}_{index:03d}')
  const [isExporting, setIsExporting] = useState(false)
  const [exportError, setExportError] = useState<UserErrorMessage | null>(null)
  const [lastExport, setLastExport] =
    useState<MultipageExportResponse | null>(null)
  const exportSeqRef = useRef(0)
  const exportControllerRef = useRef<AbortController | null>(null)

  // Authoritative backend eligibility (API-19 Mode B, scanning.py):
  // both `completed` and `needs_review` batch items can be exported.
  const batchExportableCount = useMemo(() => {
    if (!activeBatch) {
      return 0
    }
    return (
      activeBatch.progress.completed_count +
      activeBatch.progress.needs_review_count
    )
  }, [activeBatch])

  const exportConfigKey = useMemo(() => {
    const pageSig = pages
      .map((p) => `${p.page_id}:${p.state_revision}:${p.rotation_deg}`)
      .join(',')
    const selectedSig = selectedPageIds.join(',')
    const batchSig =
      sourceMode === 'batch_completed'
        ? `${activeBatch?.batch_id ?? ''}:${batchExportableCount}`
        : ''
    return [
      sessionId ?? '',
      format,
      itemFormat,
      sourceMode,
      useCustomQuality ? `custom:${customQuality}` : `tier:${qualityTier}`,
      String(dpi),
      pdfPageSize,
      fitMode,
      compression,
      String(pngCompressLevel),
      filenamePrefix,
      format === 'zip' ? namingPattern : '',
      pageSig,
      selectedSig,
      batchSig,
    ].join('|')
  }, [
    activeBatch?.batch_id,
    batchExportableCount,
    compression,
    customQuality,
    dpi,
    filenamePrefix,
    fitMode,
    format,
    itemFormat,
    namingPattern,
    pages,
    pdfPageSize,
    pngCompressLevel,
    qualityTier,
    selectedPageIds,
    sessionId,
    sourceMode,
    useCustomQuality,
  ])

  // Reset stale export readiness/loading state on configuration or session
  // transitions; ref/controller invalidation runs in useLayoutEffect below so
  // render stays pure (S5-R04, S5-R04-R).
  const [prevConfigKey, setPrevConfigKey] = useState(exportConfigKey)
  if (prevConfigKey !== exportConfigKey) {
    setPrevConfigKey(exportConfigKey)
    if (isExporting) {
      setIsExporting(false)
    }
    if (lastExport !== null) {
      setLastExport(null)
    }
  }

  const [prevSessionId, setPrevSessionId] = useState(sessionId)
  if (prevSessionId !== sessionId) {
    setPrevSessionId(sessionId)
    if (isExporting) {
      setIsExporting(false)
    }
    if (exportError !== null) {
      setExportError(null)
    }
    if (lastExport !== null) {
      setLastExport(null)
    }
  }

  useLayoutEffect(() => {
    return () => {
      exportSeqRef.current += 1
      exportControllerRef.current?.abort()
      exportControllerRef.current = null
    }
  }, [exportConfigKey, sessionId])

  const targetPages = useMemo(() => {
    if (sourceMode === 'selected_pages') {
      const sel = new Set(selectedPageIds)
      return pages.filter((p) => sel.has(p.page_id))
    }
    return pages
  }, [pages, selectedPageIds, sourceMode])

  const reviewWarningCount = useMemo(() => {
    if (sourceMode === 'batch_completed' && activeBatch) {
      return activeBatch.items.filter(
        (i) => i.needs_manual_review || i.is_clipped,
      ).length
    }
    return targetPages.filter((p) => p.needs_manual_review || p.is_clipped)
      .length
  }, [activeBatch, sourceMode, targetPages])

  const sanitizedPreview = useMemo(() => {
    const safePrefix = previewSanitizeStem(filenamePrefix)
    if (format === 'pdf') {
      return `${safePrefix}.pdf`
    }
    return `${safePrefix}.zip (entries: ${buildZipEntryPreview(namingPattern, filenamePrefix, itemFormat)}, …)`
  }, [filenamePrefix, format, itemFormat, namingPattern])

  const canExport = useMemo(() => {
    if (!sessionId || disabled || isExporting) {
      return false
    }
    if (sourceMode === 'all_pages') return pages.length > 0
    if (sourceMode === 'selected_pages') return selectedPageIds.length > 0
    return batchExportableCount > 0
  }, [
    batchExportableCount,
    disabled,
    isExporting,
    pages.length,
    selectedPageIds.length,
    sessionId,
    sourceMode,
  ])

  const handleExport = async () => {
    if (!sessionId || !canExport) {
      return
    }
    exportControllerRef.current?.abort()
    const controller = new AbortController()
    exportControllerRef.current = controller
    const seq = ++exportSeqRef.current

    setExportError(null)
    setLastExport(null)
    setIsExporting(true)
    const body: MultipageExportRequest = {
      format,
      item_format: itemFormat,
      quality: useCustomQuality ? customQuality : null,
      quality_tier: useCustomQuality ? null : qualityTier,
      dpi,
      pdf_page_size: pdfPageSize,
      fit_mode: fitMode,
      compression,
      png_compress_level: pngCompressLevel,
      filename: filenamePrefix.trim() || null,
      naming_pattern: format === 'zip' ? namingPattern.trim() || null : null,
      ...(sourceMode === 'batch_completed' && activeBatch
        ? { batch_id: activeBatch.batch_id }
        : {
            page_ids:
              sourceMode === 'selected_pages'
                ? selectedPageIds
                : pages.map((p) => p.page_id),
          }),
    }

    try {
      const response = await exportMultipage(sessionId, body, controller.signal)
      if (exportSeqRef.current !== seq || controller.signal.aborted) {
        return
      }
      setLastExport(response)
    } catch (err: unknown) {
      if (exportSeqRef.current !== seq || controller.signal.aborted) {
        return
      }
      if (!shouldSuppressError(err)) {
        setExportError(mapApiErrorToUserMessage(err))
      }
    } finally {
      if (exportControllerRef.current === controller) {
        exportControllerRef.current = null
      }
      if (exportSeqRef.current === seq) {
        setIsExporting(false)
      }
    }
  }

  return (
    <Card className="space-y-4">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="text-lg font-semibold text-slate-900 dark:text-slate-100">
            Multi-Page Export
          </h2>
          <p className="mt-0.5 text-sm text-slate-600 dark:text-slate-300">
            Build a multi-page PDF 1.4 or bulk ZIP archive directly from your
            completed scans. Synchronous exports have a 120 s backend deadline
            (130 s client timeout).
          </p>
        </div>

        <Button
          variant="primary"
          disabled={!canExport}
          isLoading={isExporting}
          loadingLabel="Exporting…"
          onClick={() => void handleExport()}
        >
          Export {format.toUpperCase()}
        </Button>
      </div>

      {reviewWarningCount > 0 && (
        <Alert
          tone="warning"
          title="Review-needed items included"
          message={`${reviewWarningCount} item(s) in this export source were flagged as Needs review or Clipped by the provisional detector. Verify them before final delivery.`}
        />
      )}

      {exportError && (
        <Alert
          tone="error"
          title={exportError.title}
          message={exportError.message}
          recoveryHint={exportError.recoveryHint}
          correlationId={exportError.correlationId}
          onDismiss={() => setExportError(null)}
        />
      )}

      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3">
        <div className="space-y-1">
          <label
            htmlFor="mp-export-format"
            className="block text-xs font-medium text-slate-700 dark:text-slate-300"
          >
            Export format
          </label>
          <select
            id="mp-export-format"
            value={format}
            onChange={(e) => setFormat(e.target.value as MultipageExportFormat)}
            disabled={disabled || isExporting}
            className="min-h-11 w-full rounded-lg border border-slate-300 bg-white px-3 text-sm text-slate-900 dark:border-slate-600 dark:bg-slate-800 dark:text-slate-100"
          >
            {MULTIPAGE_EXPORT_FORMATS.map((fmt) => (
              <option key={fmt} value={fmt}>
                {fmt.toUpperCase()}
              </option>
            ))}
          </select>
        </div>

        {format === 'zip' && (
          <div className="space-y-1">
            <label
              htmlFor="mp-zip-item-format"
              className="block text-xs font-medium text-slate-700 dark:text-slate-300"
            >
              ZIP member format
            </label>
            <select
              id="mp-zip-item-format"
              value={itemFormat}
              onChange={(e) => setItemFormat(e.target.value as ZipItemFormat)}
              disabled={disabled || isExporting}
              className="min-h-11 w-full rounded-lg border border-slate-300 bg-white px-3 text-sm text-slate-900 dark:border-slate-600 dark:bg-slate-800 dark:text-slate-100"
            >
              {ZIP_ITEM_FORMATS.map((fmt) => (
                <option key={fmt} value={fmt}>
                  {fmt.toUpperCase()}
                </option>
              ))}
            </select>
          </div>
        )}

        <div className="space-y-1">
          <label
            htmlFor="mp-export-source"
            className="block text-xs font-medium text-slate-700 dark:text-slate-300"
          >
            Source
          </label>
          <select
            id="mp-export-source"
            value={sourceMode}
            onChange={(e) => setSourceMode(e.target.value as ExportSourceMode)}
            disabled={disabled || isExporting}
            className="min-h-11 w-full rounded-lg border border-slate-300 bg-white px-3 text-sm text-slate-900 dark:border-slate-600 dark:bg-slate-800 dark:text-slate-100"
          >
            <option value="all_pages">All pages ({pages.length})</option>
            <option value="selected_pages">
              Selected pages ({selectedPageIds.length})
            </option>
            <option value="batch_completed">
              Completed batch items ({batchExportableCount})
            </option>
          </select>
        </div>

        <div className="space-y-1">
          <label
            htmlFor="mp-export-dpi"
            className="block text-xs font-medium text-slate-700 dark:text-slate-300"
          >
            Resolution (DPI)
          </label>
          <select
            id="mp-export-dpi"
            value={dpi}
            onChange={(e) => setDpi(Number(e.target.value) as ExportDpi)}
            disabled={disabled || isExporting}
            className="min-h-11 w-full rounded-lg border border-slate-300 bg-white px-3 text-sm text-slate-900 dark:border-slate-600 dark:bg-slate-800 dark:text-slate-100"
          >
            {EXPORT_DPI_OPTIONS.map((value) => (
              <option key={value} value={value}>
                {value} DPI
              </option>
            ))}
          </select>
        </div>

        <div className="space-y-1">
          <label
            htmlFor="mp-export-page-size"
            className="block text-xs font-medium text-slate-700 dark:text-slate-300"
          >
            Paper size
          </label>
          <select
            id="mp-export-page-size"
            value={pdfPageSize}
            onChange={(e) =>
              setPdfPageSize(e.target.value as ExtendedPdfPageSize)
            }
            disabled={disabled || isExporting}
            className="min-h-11 w-full rounded-lg border border-slate-300 bg-white px-3 text-sm text-slate-900 dark:border-slate-600 dark:bg-slate-800 dark:text-slate-100"
          >
            {EXTENDED_PDF_PAGE_SIZES.map((size) => (
              <option key={size} value={size}>
                {PAGE_SIZE_LABELS[size]}
              </option>
            ))}
          </select>
        </div>

        <div className="space-y-1">
          <label
            htmlFor="mp-export-fit"
            className="block text-xs font-medium text-slate-700 dark:text-slate-300"
          >
            Fit mode
          </label>
          <select
            id="mp-export-fit"
            value={fitMode}
            onChange={(e) => setFitMode(e.target.value as ExportFitMode)}
            disabled={disabled || isExporting}
            className="min-h-11 w-full rounded-lg border border-slate-300 bg-white px-3 text-sm text-slate-900 dark:border-slate-600 dark:bg-slate-800 dark:text-slate-100"
          >
            {EXPORT_FIT_MODES.map((mode) => (
              <option key={mode} value={mode}>
                {FIT_MODE_LABELS[mode]}
              </option>
            ))}
          </select>
        </div>

        {format === 'pdf' && (
          <div className="space-y-1">
            <label
              htmlFor="mp-export-compression"
              className="block text-xs font-medium text-slate-700 dark:text-slate-300"
            >
              PDF compression
            </label>
            <select
              id="mp-export-compression"
              value={compression}
              onChange={(e) =>
                setCompression(e.target.value as PdfCompression)
              }
              disabled={disabled || isExporting}
              className="min-h-11 w-full rounded-lg border border-slate-300 bg-white px-3 text-sm text-slate-900 dark:border-slate-600 dark:bg-slate-800 dark:text-slate-100"
            >
              {PDF_COMPRESSIONS.map((c) => (
                <option key={c} value={c}>
                  {c === 'jpeg' ? 'JPEG (DCTDecode)' : 'Flate (Lossless)'}
                </option>
              ))}
            </select>
          </div>
        )}

        <div className="space-y-1">
          <span className="block text-xs font-medium text-slate-700 dark:text-slate-300">
            Quality tier
          </span>
          <div className="flex flex-wrap gap-1.5">
            {EXPORT_QUALITY_TIERS.map((tier) => {
              const active = !useCustomQuality && qualityTier === tier
              return (
                <Button
                  key={tier}
                  variant={active ? 'primary' : 'secondary'}
                  size="sm"
                  aria-pressed={active}
                  disabled={disabled || isExporting}
                  onClick={() => {
                    setUseCustomQuality(false)
                    setQualityTier(tier)
                    setCustomQuality(QUALITY_TIER_VALUES[tier])
                  }}
                >
                  {tier.charAt(0).toUpperCase() + tier.slice(1)} (
                  {QUALITY_TIER_VALUES[tier]})
                </Button>
              )
            })}
          </div>
        </div>

        <div className="space-y-1">
          <label
            htmlFor="mp-custom-quality"
            className="block text-xs font-medium text-slate-700 dark:text-slate-300"
          >
            Custom quality: {customQuality}
          </label>
          <input
            id="mp-custom-quality"
            type="range"
            min={10}
            max={100}
            step={1}
            value={customQuality}
            onChange={(e) => {
              setUseCustomQuality(true)
              setCustomQuality(Number(e.target.value))
            }}
            disabled={disabled || isExporting}
            className="w-full accent-blue-600"
          />
        </div>

        {(compression === 'flate' || (format === 'zip' && itemFormat === 'png')) && (
          <div className="space-y-1">
            <label
              htmlFor="mp-png-level"
              className="block text-xs font-medium text-slate-700 dark:text-slate-300"
            >
              PNG compression level: {pngCompressLevel}
            </label>
            <input
              id="mp-png-level"
              type="range"
              min={0}
              max={9}
              step={1}
              value={pngCompressLevel}
              onChange={(e) => setPngCompressLevel(Number(e.target.value))}
              disabled={disabled || isExporting}
              className="w-full accent-blue-600"
            />
          </div>
        )}
      </div>

      <div className="grid grid-cols-1 gap-4 border-t border-slate-200 pt-4 sm:grid-cols-2 dark:border-slate-800">
        <div className="space-y-1">
          <label
            htmlFor="mp-filename-prefix"
            className="block text-xs font-medium text-slate-700 dark:text-slate-300"
          >
            Filename prefix
          </label>
          <input
            id="mp-filename-prefix"
            type="text"
            maxLength={120}
            value={filenamePrefix}
            onChange={(e) => setFilenamePrefix(e.target.value)}
            disabled={disabled || isExporting}
            placeholder="scanned_document"
            className="min-h-11 w-full rounded-lg border border-slate-300 bg-white px-3 text-sm text-slate-900 dark:border-slate-600 dark:bg-slate-800 dark:text-slate-100"
          />
        </div>

        {format === 'zip' && (
          <div className="space-y-1">
            <label
              htmlFor="mp-naming-pattern"
              className="block text-xs font-medium text-slate-700 dark:text-slate-300"
            >
              ZIP naming pattern ({'{prefix}'}, {'{date}'}, {'{index:03d}'})
            </label>
            <input
              id="mp-naming-pattern"
              type="text"
              maxLength={80}
              value={namingPattern}
              onChange={(e) => setNamingPattern(e.target.value)}
              disabled={disabled || isExporting}
              className="min-h-11 w-full rounded-lg border border-slate-300 bg-white px-3 text-sm text-slate-900 dark:border-slate-600 dark:bg-slate-800 dark:text-slate-100"
            />
            <div className="flex flex-wrap gap-1 pt-1">
              {NAMING_PATTERN_PRESETS.map((preset) => (
                <button
                  key={preset.value}
                  type="button"
                  onClick={() => setNamingPattern(preset.value)}
                  className="rounded border border-slate-300 px-2 py-0.5 text-[11px] text-slate-700 hover:bg-slate-100 dark:border-slate-600 dark:text-slate-300 dark:hover:bg-slate-800"
                >
                  {preset.label}
                </button>
              ))}
            </div>
          </div>
        )}
      </div>

      <p className="text-xs text-slate-600 dark:text-slate-400">
        Sanitized filename preview:{' '}
        <span className="font-mono font-medium text-slate-900 dark:text-slate-100">
          {sanitizedPreview}
        </span>
      </p>

      <p className="text-xs text-slate-500 dark:text-slate-400">
        Note: PDF exports preserve source raster pixel counts without upsampling
        (effective DPI reflects page placement scaling). Searchable PDF / OCR is
        unavailable in this release. If a large export times out, retry with
        fewer pages, 150 DPI, or Compact quality.
      </p>

      {isExporting && (
        <Alert
          tone="info"
          title="Generating export…"
          message="Please keep this tab open. Synchronous export may take up to 120 seconds for large stacks."
        />
      )}

      {lastExport && (
        <div className="space-y-3 rounded-lg border border-emerald-200 bg-emerald-50/70 p-4 dark:border-emerald-800 dark:bg-emerald-950/40">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="space-y-0.5 text-sm">
              <p className="font-semibold text-emerald-950 dark:text-emerald-100">
                Export ready: {lastExport.filename}
              </p>
              <p className="text-xs text-emerald-900/90 dark:text-emerald-200">
                {lastExport.page_count} page(s) ·{' '}
                {formatFileSize(lastExport.size_bytes)} ·{' '}
                {lastExport.format.toUpperCase()}
              </p>
            </div>
            {sessionId && (
              <a
                href={buildExportDownloadUrl(sessionId, lastExport.export_id)}
                download={lastExport.filename}
                className="inline-flex min-h-11 items-center rounded-lg bg-emerald-700 px-4 text-sm font-medium text-white hover:bg-emerald-800 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-emerald-600"
              >
                Download {lastExport.format.toUpperCase()}
              </a>
            )}
          </div>

          {lastExport.skipped_items.length > 0 && (
            <Alert
              tone="warning"
              title={`${lastExport.skipped_items.length} item(s) skipped`}
              message={`Incomplete or failed items were excluded: ${lastExport.skipped_items
                .map((s) => `${s.image_id} (${s.reason_code})`)
                .join(', ')}`}
            />
          )}
        </div>
      )}
    </Card>
  )
}
