import { describe, expect, it } from 'vitest'
import {
  formatDimensions,
  formatFileSize,
  getFileExtension,
  MAX_UPLOAD_BYTES,
  validateImageFile,
} from './validation'

function makeFile(name: string, type: string, size: number): File {
  const bytes = new Uint8Array(Math.min(size, 64))
  const file = new File([bytes], name, { type })
  Object.defineProperty(file, 'size', { value: size })
  return file
}

describe('validation utilities', () => {
  it('extracts lowercased file extensions safely', () => {
    expect(getFileExtension('scan.JPG')).toBe('.jpg')
    expect(getFileExtension('a.b.webp')).toBe('.webp')
    expect(getFileExtension('noext')).toBeNull()
    expect(getFileExtension('trailing.')).toBeNull()
  })

  it('accepts valid JPEG, PNG, and WEBP files', () => {
    expect(validateImageFile(makeFile('doc.jpg', 'image/jpeg', 1024))).toEqual({
      valid: true,
      error: null,
      warning: null,
      detectedFormat: 'JPEG',
    })
    expect(validateImageFile(makeFile('doc.jpeg', 'image/jpeg', 1024)).valid).toBe(true)
    expect(validateImageFile(makeFile('doc.png', 'image/png', 2048)).detectedFormat).toBe('PNG')
    expect(validateImageFile(makeFile('doc.webp', 'image/webp', 4096)).detectedFormat).toBe('WEBP')
  })

  it('rejects empty and oversized files', () => {
    const empty = validateImageFile(makeFile('empty.png', 'image/png', 0))
    expect(empty.valid).toBe(false)
    expect(empty.error?.code).toBe('empty_file')

    const large = validateImageFile(
      makeFile('huge.jpg', 'image/jpeg', MAX_UPLOAD_BYTES + 1),
    )
    expect(large.valid).toBe(false)
    expect(large.error?.code).toBe('file_too_large')
  })

  it('rejects BMP, TIFF, PDF, TXT, and MIME/extension mismatches', () => {
    const bmp = validateImageFile(makeFile('scan.bmp', 'image/bmp', 1024))
    expect(bmp.valid).toBe(false)
    expect(bmp.error?.code).toBe('unsupported_extension')
    expect(bmp.error?.message).toContain('not currently supported')

    const tiff = validateImageFile(makeFile('scan.tiff', 'image/tiff', 1024))
    expect(tiff.valid).toBe(false)
    expect(tiff.error?.message).toContain('not currently supported')

    const pdf = validateImageFile(makeFile('doc.pdf', 'application/pdf', 1024))
    expect(pdf.valid).toBe(false)
    expect(pdf.error?.code).toBe('unsupported_extension')

    const txt = validateImageFile(makeFile('note.txt', 'text/plain', 128))
    expect(txt.valid).toBe(false)

    const mismatch = validateImageFile(makeFile('photo.jpg', 'image/png', 1024))
    expect(mismatch.valid).toBe(false)
    expect(mismatch.error?.code).toBe('format_mismatch')
  })

  it('rejects unsupported MIME when filename has no extension', () => {
    const res = validateImageFile(makeFile('bitmap', 'image/bmp', 512))
    expect(res.valid).toBe(false)
    expect(res.error?.code).toBe('unsupported_mime_type')
  })

  it('accepts supported extension with empty MIME and returns warning', () => {
    const res = validateImageFile(makeFile('scan.png', '', 512))
    expect(res.valid).toBe(true)
    expect(res.detectedFormat).toBe('PNG')
    expect(res.warning).toBeTruthy()
  })

  it('formats file sizes and dimensions cleanly', () => {
    expect(formatFileSize(512)).toBe('512 B')
    expect(formatFileSize(2048)).toBe('2.0 KB')
    expect(formatFileSize(2.5 * 1024 * 1024)).toBe('2.50 MB')
    expect(formatFileSize(12.3 * 1024 * 1024)).toBe('12.3 MB')
    expect(formatDimensions(1200, 1600)).toBe('1200 × 1600 px')
    expect(formatDimensions(0, 1600)).toBe('Unknown dimensions')
    expect(formatDimensions(-10, 1600)).toBe('Unknown dimensions')
    expect(formatDimensions(Number.NaN, 1600)).toBe('Unknown dimensions')
    expect(formatDimensions(Number.POSITIVE_INFINITY, 100)).toBe(
      'Unknown dimensions',
    )
    expect(formatDimensions(100, Number.NEGATIVE_INFINITY)).toBe(
      'Unknown dimensions',
    )
  })
})
