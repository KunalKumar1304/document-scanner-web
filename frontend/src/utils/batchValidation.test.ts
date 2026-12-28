import { describe, expect, it } from 'vitest'
import {
  MAX_BATCH_UPLOAD_FILES,
  validateBatchSelection,
} from './batchValidation'
import { MAX_UPLOAD_BYTES } from './validation'

function makeFile(name: string, size: number, type: string): File {
  const bytes = new Uint8Array(Math.min(size, 64))
  const file = new File([bytes], name, { type })
  if (size !== bytes.byteLength) {
    Object.defineProperty(file, 'size', { value: size })
  }
  return file
}

describe('validateBatchSelection', () => {
  it('accepts JPEG, PNG, and WEBP files', () => {
    const files = [
      makeFile('a.jpg', 1024, 'image/jpeg'),
      makeFile('b.png', 2048, 'image/png'),
      makeFile('c.webp', 3072, 'image/webp'),
    ]
    const res = validateBatchSelection(files)
    expect(res.acceptedCount).toBe(3)
    expect(res.rejectedCount).toBe(0)
    expect(res.exceedsChunkLimit).toBe(false)
    expect(res.chunkCount).toBe(1)
    expect(res.totalValidBytes).toBe(6144)
    expect(res.results.map((r) => r.detectedFormat)).toEqual([
      'JPEG',
      'PNG',
      'WEBP',
    ])
  })

  it('rejects BMP, TIFF, empty, and oversized files without blocking valid ones', () => {
    const files = [
      makeFile('valid.png', 512, 'image/png'),
      makeFile('legacy.bmp', 512, 'image/bmp'),
      makeFile('scan.tiff', 512, 'image/tiff'),
      makeFile('empty.jpg', 0, 'image/jpeg'),
      makeFile('huge.webp', MAX_UPLOAD_BYTES + 1, 'image/webp'),
      makeFile('also_valid.jpeg', 256, 'image/jpeg'),
    ]
    const res = validateBatchSelection(files)
    expect(res.acceptedCount).toBe(2)
    expect(res.rejectedCount).toBe(4)
    expect(res.validFiles.map((f) => f.name)).toEqual([
      'valid.png',
      'also_valid.jpeg',
    ])
    expect(res.results[1].error?.code).toBe('unsupported_extension')
    expect(res.results[2].error?.code).toBe('unsupported_extension')
    expect(res.results[3].error?.code).toBe('empty_file')
    expect(res.results[4].error?.code).toBe('file_too_large')
  })

  it('chunks selections exceeding 20 files into <= 20-file groups', () => {
    const files = Array.from({ length: 45 }, (_, idx) =>
      makeFile(`page_${idx}.png`, 100, 'image/png'),
    )
    const res = validateBatchSelection(files)
    expect(res.exceedsChunkLimit).toBe(true)
    expect(res.acceptedCount).toBe(45)
    expect(res.chunkCount).toBe(3)
    expect(res.chunks.map((c) => c.length)).toEqual([
      MAX_BATCH_UPLOAD_FILES,
      MAX_BATCH_UPLOAD_FILES,
      5,
    ])
  })
})
