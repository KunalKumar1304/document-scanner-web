import { useState, type ReactNode } from 'react'
import type { UploadedDocumentImage } from '../../types/api'
import { cn } from '../../utils/cn'
import { formatDimensions, formatFileSize } from '../../utils/validation'
import Spinner from '../ui/Spinner'

export interface ImagePreviewProps {
  image: UploadedDocumentImage
  localPreviewUrl: string | null
  isReplacing?: boolean
  onPreviewError: (imageId: string) => void
  onImageElementReady?: (element: HTMLImageElement | null) => void
  overlaySlot?: ReactNode
  variantLabel?: string
  className?: string
}

export default function ImagePreview({
  image,
  localPreviewUrl,
  isReplacing = false,
  onPreviewError,
  onImageElementReady,
  overlaySlot,
  variantLabel,
  className,
}: ImagePreviewProps) {
  const [loadedImageId, setLoadedImageId] = useState<string | null>(null)
  const [failedImageId, setFailedImageId] = useState<string | null>(null)

  const previewSrc = localPreviewUrl ?? image.previewUrl
  const isLoaded = loadedImageId === image.imageId
  const hasFailed = failedImageId === image.imageId
  const dimensionsLabel = formatDimensions(image.width, image.height)
  const altText = variantLabel
    ? `${variantLabel} preview of document image ${image.fileName} (${dimensionsLabel})`
    : `Preview of uploaded document image ${image.fileName} (${dimensionsLabel}, ${image.format})`

  const handleLoad = () => {
    setLoadedImageId(image.imageId)
    if (failedImageId === image.imageId) {
      setFailedImageId(null)
    }
  }

  const handleError = () => {
    setFailedImageId(image.imageId)
    onPreviewError(image.imageId)
  }

  return (
    <div className={cn('space-y-4', className)}>
      {/* Matte surround keeps white document pages distinct in Light and Dark modes */}
      <div className="relative flex min-h-72 items-center justify-center overflow-hidden rounded-xl border border-slate-300 bg-slate-100 p-4 sm:min-h-[380px] sm:p-6 dark:border-slate-700 dark:bg-slate-800">
        {!isLoaded && !hasFailed && (
          <div className="absolute inset-0 flex flex-col items-center justify-center gap-2 text-slate-700 dark:text-slate-200">
            <Spinner size="md" label="Loading image preview" showLabel />
          </div>
        )}

        {hasFailed ? (
          <div className="flex max-w-sm flex-col items-center gap-2 text-center text-sm text-slate-600 dark:text-slate-300">
            <svg
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              strokeWidth={1.5}
              aria-hidden="true"
              focusable="false"
              className="h-10 w-10 text-slate-400 dark:text-slate-500"
            >
              <path
                strokeLinecap="round"
                strokeLinejoin="round"
                d="m2.25 15.75 5.159-5.159a2.25 2.25 0 0 1 3.182 0l5.159 5.159m-1.5-1.5 1.409-1.409a2.25 2.25 0 0 1 3.182 0l2.909 2.909M3.75 21h16.5A1.5 1.5 0 0 0 21.75 19.5V4.5A1.5 1.5 0 0 0 20.25 3H3.75A1.5 1.5 0 0 0 2.25 4.5v15A1.5 1.5 0 0 0 3.75 21Z"
              />
            </svg>
            <p className="font-medium text-slate-800 dark:text-slate-200">
              Image preview could not be loaded.
            </p>
            <p className="text-xs">
              Use Replace image to upload a new file, or start a new session.
            </p>
          </div>
        ) : (
          <div className="relative flex max-w-full items-center justify-center">
            <img
              key={image.imageId}
              ref={(el) => onImageElementReady?.(el)}
              src={previewSrc}
              alt={altText}
              onLoad={handleLoad}
              onError={handleError}
              className={cn(
                'max-h-[70vh] w-auto max-w-full rounded-sm object-contain shadow-md ring-1 ring-slate-900/10 transition-opacity motion-reduce:transition-none dark:ring-white/15',
                isLoaded ? 'opacity-100' : 'opacity-0',
                isReplacing && 'opacity-50',
              )}
            />
            {isLoaded ? overlaySlot : null}
          </div>
        )}

        {isReplacing && (
          <div
            role="status"
            className="absolute inset-x-4 bottom-4 mx-auto flex w-fit items-center gap-2 rounded-lg border border-slate-300 bg-white/95 px-4 py-2 text-sm font-medium text-slate-900 shadow-sm dark:border-slate-600 dark:bg-slate-900/95 dark:text-slate-100"
          >
            <Spinner size="sm" label="Uploading replacement image" />
            <span>Uploading replacement… current image stays active.</span>
          </div>
        )}
      </div>

      <dl className="grid grid-cols-2 gap-3 rounded-lg border border-slate-200 bg-white p-4 text-sm sm:grid-cols-4 dark:border-slate-800 dark:bg-slate-900">
        <div className="min-w-0">
          <dt className="text-xs font-medium text-slate-600 dark:text-slate-400">
            File name
          </dt>
          <dd
            className="mt-0.5 truncate font-medium text-slate-900 dark:text-slate-100"
            title={image.fileName}
          >
            {image.fileName}
          </dd>
        </div>
        <div>
          <dt className="text-xs font-medium text-slate-600 dark:text-slate-400">
            Dimensions
          </dt>
          <dd className="mt-0.5 font-medium text-slate-900 dark:text-slate-100">
            {dimensionsLabel}
          </dd>
        </div>
        <div>
          <dt className="text-xs font-medium text-slate-600 dark:text-slate-400">
            Format
          </dt>
          <dd className="mt-0.5 font-medium text-slate-900 dark:text-slate-100">
            {image.format}
          </dd>
        </div>
        <div>
          <dt className="text-xs font-medium text-slate-600 dark:text-slate-400">
            File size (client)
          </dt>
          <dd className="mt-0.5 font-medium text-slate-900 dark:text-slate-100">
            {formatFileSize(image.sizeBytes)}
          </dd>
        </div>
      </dl>
    </div>
  )
}
