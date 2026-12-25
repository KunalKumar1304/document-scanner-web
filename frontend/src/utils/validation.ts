/**
 * Client-side image upload pre-validation aligned strictly with the live Phase 4
 * backend (`backend/app/core/config.py`, `upload_validator.py`).
 *
 * Supported formats: JPEG, PNG, WEBP only.
 * NOTE (SRS v1.3 F01 `PARTIAL`, R-01): BMP and TIFF are currently unavailable on
 * the backend and intentionally rejected here to prevent misleading 415 failures.
 */

export const SUPPORTED_IMAGE_FORMATS = ['JPEG', 'PNG', 'WEBP'] as const
export type SupportedImageFormat = (typeof SUPPORTED_IMAGE_FORMATS)[number]

export const ALLOWED_IMAGE_EXTENSIONS = [
  '.jpg',
  '.jpeg',
  '.png',
  '.webp',
] as const

export const ALLOWED_IMAGE_MIME_TYPES = [
  'image/jpeg',
  'image/png',
  'image/webp',
] as const

export const IMAGE_ACCEPT_ATTRIBUTE = [
  ...ALLOWED_IMAGE_EXTENSIONS,
  ...ALLOWED_IMAGE_MIME_TYPES,
].join(',')

export const MAX_UPLOAD_BYTES = 25 * 1024 * 1024 // 25 MiB (backend default)
export const MAX_IMAGE_WIDTH = 12_000
export const MAX_IMAGE_HEIGHT = 12_000
export const MAX_IMAGE_PIXELS = 40_000_000

const EXTENSION_TO_FORMAT: Record<string, SupportedImageFormat> = {
  '.jpg': 'JPEG',
  '.jpeg': 'JPEG',
  '.png': 'PNG',
  '.webp': 'WEBP',
}

const MIME_TO_FORMAT: Record<string, SupportedImageFormat> = {
  'image/jpeg': 'JPEG',
  'image/png': 'PNG',
  'image/webp': 'WEBP',
}

export type ValidationErrorCode =
  | 'empty_file'
  | 'file_too_large'
  | 'unsupported_extension'
  | 'unsupported_mime_type'
  | 'format_mismatch'

export interface FileValidationError {
  code: ValidationErrorCode
  message: string
  recoveryHint: string
}

export interface FileValidationResult {
  valid: boolean
  error: FileValidationError | null
  warning: string | null
  detectedFormat: SupportedImageFormat | null
}

/** Extract the lowercased file extension (including leading dot), if present. */
export function getFileExtension(fileName: string): string | null {
  const lastDot = fileName.lastIndexOf('.')
  if (lastDot < 0 || lastDot === fileName.length - 1) {
    return null
  }
  return fileName.slice(lastDot).toLowerCase()
}

/**
 * Perform preliminary client-side validation for a single selected/dropped image.
 * Authoritative magic-byte, decode, and pixel-bomb checks remain on the backend.
 */
export function validateImageFile(file: File): FileValidationResult {
  if (file.size <= 0) {
    return {
      valid: false,
      error: {
        code: 'empty_file',
        message: 'The selected file is empty.',
        recoveryHint: 'Choose a valid JPEG, PNG, or WEBP image file.',
      },
      warning: null,
      detectedFormat: null,
    }
  }

  if (file.size > MAX_UPLOAD_BYTES) {
    return {
      valid: false,
      error: {
        code: 'file_too_large',
        message: `File size (${formatFileSize(file.size)}) exceeds the ${formatFileSize(MAX_UPLOAD_BYTES)} limit.`,
        recoveryHint: 'Compress or resize the image below 25 MB and try again.',
      },
      warning: null,
      detectedFormat: null,
    }
  }

  const ext = getFileExtension(file.name)
  const extFormat = ext ? (EXTENSION_TO_FORMAT[ext] ?? null) : null
  const normalizedMime = file.type.trim().toLowerCase()
  const mimeFormat = normalizedMime
    ? (MIME_TO_FORMAT[normalizedMime] ?? null)
    : null

  if (ext !== null && extFormat === null) {
    const isBmpOrTiff = ext === '.bmp' || ext === '.tif' || ext === '.tiff'
    return {
      valid: false,
      error: {
        code: 'unsupported_extension',
        message: isBmpOrTiff
          ? `The ${ext.toUpperCase()} format is not currently supported by the backend.`
          : `Unsupported file extension (${ext}).`,
        recoveryHint: 'Select a JPEG (.jpg/.jpeg), PNG (.png), or WEBP (.webp) image.',
      },
      warning: null,
      detectedFormat: null,
    }
  }

  if (normalizedMime && mimeFormat === null) {
    const isBmpOrTiffMime =
      normalizedMime === 'image/bmp' ||
      normalizedMime === 'image/x-ms-bmp' ||
      normalizedMime === 'image/tiff'
    return {
      valid: false,
      error: {
        code: 'unsupported_mime_type',
        message: isBmpOrTiffMime
          ? 'BMP and TIFF images are not currently supported by the backend.'
          : `Unsupported file type (${normalizedMime}).`,
        recoveryHint: 'Select a JPEG, PNG, or WEBP image file.',
      },
      warning: null,
      detectedFormat: null,
    }
  }

  if (extFormat === null && mimeFormat === null) {
    return {
      valid: false,
      error: {
        code: 'unsupported_extension',
        message: 'Could not confirm a supported image format for this file.',
        recoveryHint: 'Select a JPEG (.jpg/.jpeg), PNG (.png), or WEBP (.webp) image.',
      },
      warning: null,
      detectedFormat: null,
    }
  }

  if (extFormat !== null && mimeFormat !== null && extFormat !== mimeFormat) {
    return {
      valid: false,
      error: {
        code: 'format_mismatch',
        message: `File extension (${ext}) does not match the reported file type (${normalizedMime}).`,
        recoveryHint: 'Ensure the file is a valid JPEG, PNG, or WEBP image with the matching extension.',
      },
      warning: null,
      detectedFormat: null,
    }
  }

  const warning =
    normalizedMime === ''
      ? 'File type metadata was empty; the backend will verify the image signature on upload.'
      : null

  return {
    valid: true,
    error: null,
    warning,
    detectedFormat: extFormat ?? mimeFormat,
  }
}

/** Format byte counts into concise human-readable units. */
export function formatFileSize(bytes: number): string {
  if (!Number.isFinite(bytes) || bytes < 0) {
    return '0 B'
  }
  if (bytes < 1024) {
    return `${Math.round(bytes)} B`
  }
  if (bytes < 1024 * 1024) {
    return `${(bytes / 1024).toFixed(1)} KB`
  }
  return `${(bytes / (1024 * 1024)).toFixed(bytes >= 10 * 1024 * 1024 ? 1 : 2)} MB`
}

/** Format image dimensions consistently for metadata display and alt text. */
export function formatDimensions(width: number, height: number): string {
  if (
    !Number.isFinite(width) ||
    !Number.isFinite(height) ||
    width <= 0 ||
    height <= 0
  ) {
    return 'Unknown dimensions'
  }
  return `${width} × ${height} px`
}
