/**
 * Multi-file client-side validation and chunking helpers for Phase 8 Stage 4.
 *
 * Reuses `validateImageFile()` directly so JPEG/PNG/WEBP-only rules and the
 * 25 MiB per-file limit remain defined in a single place (`utils/validation.ts`).
 * BMP and TIFF are intentionally rejected to match the backend contract (D6).
 */

import {
  validateImageFile,
  type FileValidationError,
  type SupportedImageFormat,
} from './validation'

export const MAX_BATCH_UPLOAD_FILES = 20
export const MAX_BATCH_UPLOAD_TOTAL_BYTES = 150 * 1024 * 1024 // 150 MiB

export interface BatchFileValidationItem {
  index: number
  file: File
  valid: boolean
  error: FileValidationError | null
  warning: string | null
  detectedFormat: SupportedImageFormat | null
}

export interface BatchSelectionResult {
  results: BatchFileValidationItem[]
  validFiles: File[]
  chunks: File[][]
  acceptedCount: number
  rejectedCount: number
  chunkCount: number
  exceedsChunkLimit: boolean
  totalValidBytes: number
}

export interface ValidateBatchSelectionOptions {
  maxFilesPerChunk?: number
}

/**
 * Validate every selected/dropped file independently and split valid files into
 * deterministic chunks of at most `maxFilesPerChunk` (default 20).
 * Invalid files never block otherwise valid files.
 */
export function validateBatchSelection(
  files: readonly File[],
  options: ValidateBatchSelectionOptions = {},
): BatchSelectionResult {
  const maxPerChunk = Math.max(
    1,
    Math.floor(options.maxFilesPerChunk ?? MAX_BATCH_UPLOAD_FILES),
  )

  const results: BatchFileValidationItem[] = []
  const validFiles: File[] = []
  let totalValidBytes = 0

  for (let index = 0; index < files.length; index += 1) {
    const file = files[index]
    const validation = validateImageFile(file)
    results.push({
      index,
      file,
      valid: validation.valid,
      error: validation.error,
      warning: validation.warning,
      detectedFormat: validation.detectedFormat,
    })
    if (validation.valid) {
      validFiles.push(file)
      totalValidBytes += file.size
    }
  }

  const chunks: File[][] = []
  for (let start = 0; start < validFiles.length; start += maxPerChunk) {
    chunks.push(validFiles.slice(start, start + maxPerChunk))
  }

  const acceptedCount = validFiles.length
  const rejectedCount = results.length - acceptedCount

  return {
    results,
    validFiles,
    chunks,
    acceptedCount,
    rejectedCount,
    chunkCount: chunks.length,
    exceedsChunkLimit: files.length > maxPerChunk || validFiles.length > maxPerChunk,
    totalValidBytes,
  }
}
