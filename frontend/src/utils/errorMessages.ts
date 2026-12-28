/**
 * Translates structured API, validation, timeout, and network errors into
 * plain-language user messages with concrete recovery guidance (SRS v1.3 F91).
 *
 * Guarantees raw stack traces and `[object Object]` never surface to end users.
 */

export type ErrorRecoveryAction =
  | 'retry'
  | 'choose_file'
  | 'new_session'
  | 'check_backend'
  | 'none'

export interface UserErrorMessage {
  title: string
  message: string
  recoveryHint: string
  retryable: boolean
  actionType: ErrorRecoveryAction
  correlationId: string | null
  code: string
}

/** Structural interface matching ApiClientError without circular imports. */
export interface ApiErrorLike {
  name: string
  message: string
  status: number | null
  code: string
  correlationId: string | null
  isNetworkError: boolean
  isTimeout: boolean
  isAborted: boolean
}

export function isApiErrorLike(error: unknown): error is ApiErrorLike {
  if (typeof error !== 'object' || error === null) {
    return false
  }
  const candidate = error as Record<string, unknown>
  return (
    typeof candidate.name === 'string' &&
    typeof candidate.code === 'string' &&
    typeof candidate.message === 'string' &&
    (candidate.status === null || typeof candidate.status === 'number') &&
    (candidate.correlationId === null ||
      typeof candidate.correlationId === 'string') &&
    typeof candidate.isNetworkError === 'boolean' &&
    typeof candidate.isTimeout === 'boolean' &&
    typeof candidate.isAborted === 'boolean'
  )
}

/**
 * Returns true for intentional caller/user cancellations that must never be
 * surfaced as ordinary API failures.
 */
export function shouldSuppressError(error: unknown): boolean {
  return isApiErrorLike(error) && error.isAborted && !error.isTimeout
}

interface CodeMapping {
  title: string
  message: string
  recoveryHint: string
  retryable: boolean
  actionType: ErrorRecoveryAction
}

const ERROR_CODE_MAP: Record<string, CodeMapping> = {
  empty_upload: {
    title: 'Empty File',
    message: 'The uploaded file contained no image data.',
    recoveryHint: 'Select a valid JPEG, PNG, or WEBP image and try again.',
    retryable: false,
    actionType: 'choose_file',
  },
  upload_too_large: {
    title: 'File Too Large',
    message: 'The image exceeds the maximum allowed upload size.',
    recoveryHint: 'Compress or resize the image under 25 MB and upload again.',
    retryable: false,
    actionType: 'choose_file',
  },
  image_pixel_limit_exceeded: {
    title: 'Image Resolution Too High',
    message: 'The image exceeds the safe pixel count limit.',
    recoveryHint: 'Resize the image below 40 megapixels and try again.',
    retryable: false,
    actionType: 'choose_file',
  },
  image_dimensions_exceeded: {
    title: 'Image Dimensions Exceeded',
    message: 'The image width or height exceeds the allowed limit.',
    recoveryHint: 'Resize the image within 12,000 × 12,000 px and try again.',
    retryable: false,
    actionType: 'choose_file',
  },
  invalid_image_signature: {
    title: 'Invalid Image File',
    message: 'The file content does not match a supported JPEG, PNG, or WEBP signature.',
    recoveryHint: 'Choose an uncorrupted JPEG, PNG, or WEBP image file.',
    retryable: false,
    actionType: 'choose_file',
  },
  format_mismatch: {
    title: 'File Format Mismatch',
    message: 'The file extension does not match the actual image data.',
    recoveryHint: 'Export or rename the file to match its real format (JPEG, PNG, or WEBP).',
    retryable: false,
    actionType: 'choose_file',
  },
  unsupported_format: {
    title: 'Unsupported Image Format',
    message: 'Only JPEG, PNG, and WEBP images are currently supported by the backend.',
    recoveryHint: 'Convert the file to JPEG, PNG, or WEBP before uploading.',
    retryable: false,
    actionType: 'choose_file',
  },
  invalid_filename: {
    title: 'Invalid Filename',
    message: 'The uploaded filename could not be accepted.',
    recoveryHint: 'Rename the file using standard characters and try again.',
    retryable: false,
    actionType: 'choose_file',
  },
  invalid_dimensions: {
    title: 'Invalid Image Dimensions',
    message: 'The backend could not read valid image dimensions from this file.',
    recoveryHint: 'Try re-saving or choosing a different JPEG, PNG, or WEBP image.',
    retryable: false,
    actionType: 'choose_file',
  },
  decompression_bomb_detected: {
    title: 'Image Too Complex',
    message: 'The image was rejected by decompression-bomb safety limits.',
    recoveryHint: 'Resize or re-export the image at standard dimensions and try again.',
    retryable: false,
    actionType: 'choose_file',
  },
  malformed_image: {
    title: 'Unreadable Image File',
    message: 'The uploaded file contains malformed or corrupted image data.',
    recoveryHint: 'Re-export the image or choose a different JPEG, PNG, or WEBP file.',
    retryable: false,
    actionType: 'choose_file',
  },
  invalid_session_id: {
    title: 'Invalid Session ID',
    message: 'The active session identifier is invalid.',
    recoveryHint: 'Start a new session and try again.',
    retryable: false,
    actionType: 'new_session',
  },
  invalid_image_id: {
    title: 'Invalid Image ID',
    message: 'The requested image identifier is invalid.',
    recoveryHint: 'Upload a valid image to continue.',
    retryable: false,
    actionType: 'choose_file',
  },
  session_ownership_violation: {
    title: 'Session Access Denied',
    message: 'You do not have permission to access this session.',
    recoveryHint: 'Start a new session to continue.',
    retryable: false,
    actionType: 'new_session',
  },
  invalid_host: {
    title: 'Host Rejected',
    message: 'The backend rejected the request Host header.',
    recoveryHint: 'Access the app via http://localhost:5173 or http://127.0.0.1:5173.',
    retryable: false,
    actionType: 'check_backend',
  },
  session_not_found: {
    title: 'Session Expired or Unavailable',
    message: 'Your active scanning session could not be found on the backend.',
    recoveryHint: 'Start a new session to continue uploading images.',
    retryable: false,
    actionType: 'new_session',
  },
  session_expired: {
    title: 'Session Expired',
    message: 'Your temporary session expired due to inactivity or maximum lifetime.',
    recoveryHint: 'Start a new session and upload your image again.',
    retryable: false,
    actionType: 'new_session',
  },
  session_closing: {
    title: 'Session Closing',
    message: 'This session is currently closing and cannot accept new operations.',
    recoveryHint: 'Wait a moment or start a new session.',
    retryable: false,
    actionType: 'new_session',
  },
  session_cleanup_pending: {
    title: 'Session Cleanup In Progress',
    message: 'Active operations are still finishing before this session can be deleted.',
    recoveryHint: 'Wait a few seconds and retry deleting the session.',
    retryable: true,
    actionType: 'retry',
  },
  session_capacity_exceeded: {
    title: 'Session Limit Reached',
    message: 'The backend has reached its maximum number of active sessions.',
    recoveryHint: 'Close unused sessions or retry shortly.',
    retryable: true,
    actionType: 'retry',
  },
  image_not_found: {
    title: 'Image Not Found',
    message: 'The requested image is no longer available in this session.',
    recoveryHint: 'Upload a new image to continue.',
    retryable: false,
    actionType: 'choose_file',
  },
  invalid_origin: {
    title: 'Request Origin Rejected',
    message: 'The backend rejected this request because the browser origin is not allowed.',
    recoveryHint: 'Open the app at the configured origin (e.g., http://localhost:5173 or http://127.0.0.1:5173).',
    retryable: false,
    actionType: 'check_backend',
  },
  invalid_referer: {
    title: 'Request Referer Rejected',
    message: 'The backend rejected this request because the referer origin is not allowed.',
    recoveryHint: 'Open the app at the configured origin and retry.',
    retryable: false,
    actionType: 'check_backend',
  },
  missing_origin: {
    title: 'Origin Header Required',
    message: 'The backend requires an allowed Origin or Referer header for this request.',
    recoveryHint: 'Reload the page directly from the app origin and try again.',
    retryable: false,
    actionType: 'check_backend',
  },
  csrf_failed: {
    title: 'Security Token Check Failed',
    message: 'The request could not be verified because the CSRF token was missing or invalid.',
    recoveryHint: 'Reload the page to refresh your session security token and retry.',
    retryable: true,
    actionType: 'retry',
  },
  rate_limited: {
    title: 'Too Many Requests',
    message: 'The backend temporarily rate-limited requests to protect stability.',
    recoveryHint: 'Wait a moment and retry the action.',
    retryable: true,
    actionType: 'retry',
  },
  server_busy: {
    title: 'Backend Busy',
    message: 'The backend is currently at maximum concurrent request capacity.',
    recoveryHint: 'Wait a moment and retry.',
    retryable: true,
    actionType: 'retry',
  },
  storage_permission_error: {
    title: 'Backend Storage Error',
    message: 'The backend could not verify secure temporary storage permissions.',
    recoveryHint: 'Check backend storage configuration and retry once resolved.',
    retryable: true,
    actionType: 'check_backend',
  },
  upload_timeout: {
    title: 'Upload Timed Out',
    message: 'Receiving the image data exceeded the backend timeout.',
    recoveryHint: 'Check your connection or try a smaller image.',
    retryable: true,
    actionType: 'retry',
  },
  request_timeout: {
    title: 'Request Timed Out',
    message: 'The backend took too long to finish processing this request.',
    recoveryHint: 'Retry the operation or check backend responsiveness.',
    retryable: true,
    actionType: 'retry',
  },
  readiness_timeout: {
    title: 'Readiness Check Timed Out',
    message: 'The backend readiness probe did not respond before its deadline.',
    recoveryHint: 'Retry the status check in a moment.',
    retryable: true,
    actionType: 'retry',
  },
  internal_error: {
    title: 'Unexpected Server Error',
    message: 'The backend encountered an unexpected internal error.',
    recoveryHint: 'Retry the action. If it continues, reference the correlation ID.',
    retryable: true,
    actionType: 'retry',
  },
  invalid_quad: {
    title: 'Invalid Document Corners',
    message: 'The detected or supplied document corners do not form a valid quadrilateral.',
    recoveryHint: 'Run detection again or replace the image with a clearer capture.',
    retryable: true,
    actionType: 'retry',
  },
  singular_homography: {
    title: 'Perspective Transform Failed',
    message: 'The document boundary could not be rectified into a flat page.',
    recoveryHint: 'Try a less extreme camera angle or upload a clearer image.',
    retryable: false,
    actionType: 'choose_file',
  },
  degenerate_output_dimensions: {
    title: 'Invalid Scan Dimensions',
    message: 'The computed scan dimensions are too small to process.',
    recoveryHint: 'Replace the image with a higher-resolution capture.',
    retryable: false,
    actionType: 'choose_file',
  },
  scan_required: {
    title: 'Scan Required First',
    message: 'The document must be scanned before applying enhancements or exporting.',
    recoveryHint: 'Select Scan document first, then adjust enhancements or export.',
    retryable: true,
    actionType: 'retry',
  },
  variant_not_found: {
    title: 'Preview Unavailable',
    message: 'The requested processed preview is no longer available.',
    recoveryHint: 'Run Scan document again to regenerate the preview.',
    retryable: true,
    actionType: 'retry',
  },
  export_not_found: {
    title: 'Export Not Found',
    message: 'The generated export file could not be found in this session.',
    recoveryHint: 'Generate the export again to download a fresh copy.',
    retryable: true,
    actionType: 'retry',
  },
  // Phase 9 Stage 4 quality & classification mappings.
  warped_image_unavailable: {
    title: 'Warped Scan Unavailable',
    message: 'No warped scan exists for this image yet.',
    recoveryHint: 'Run Scan document first, or switch the target to Original.',
    retryable: false,
    actionType: 'none',
  },
  invalid_image_state: {
    title: 'Unsupported Image State',
    message: 'The stored image could not be decoded for analysis.',
    recoveryHint: 'Replace the image with a valid JPEG, PNG, or WEBP capture.',
    retryable: false,
    actionType: 'choose_file',
  },
  // Phase 8 Stage 4 batch upload, batch queue, page stack & camera mappings.
  batch_not_found: {
    title: 'Batch Not Found',
    message: 'This batch job could not be found. It may have expired or been cleared after a server restart.',
    recoveryHint: 'Submit a new batch using your uploaded images or upload again.',
    retryable: false,
    actionType: 'choose_file',
  },
  batch_capacity_exceeded: {
    title: 'Too Many Active Batches',
    message: 'This session already has the maximum number of active batches running.',
    recoveryHint: 'Wait for a running batch to finish or cancel one, then retry.',
    retryable: true,
    actionType: 'retry',
  },
  batch_already_terminal: {
    title: 'Batch Already Finished',
    message: 'This batch has already completed, failed, or been cancelled and cannot be cancelled again.',
    recoveryHint: 'Refresh the batch status or retry failed items if available.',
    retryable: false,
    actionType: 'none',
  },
  batch_not_terminal: {
    title: 'Batch Still Active',
    message: 'Failed items cannot be retried until the source batch finishes.',
    recoveryHint: 'Wait for the batch to stop or cancel it first.',
    retryable: true,
    actionType: 'retry',
  },
  batch_upload_limit_exceeded: {
    title: 'Too Many Files in Request',
    message: 'A single batch upload request can contain at most 20 files.',
    recoveryHint: 'Upload files in smaller groups of 20 or fewer.',
    retryable: false,
    actionType: 'choose_file',
  },
  empty_batch_upload: {
    title: 'No Files Selected',
    message: 'At least one valid image file is required for a batch upload.',
    recoveryHint: 'Select one or more JPEG, PNG, or WEBP images and try again.',
    retryable: false,
    actionType: 'choose_file',
  },
  upload_batch_size_exceeded: {
    title: 'Batch Upload Size Limit Reached',
    message: 'The combined size of files in this upload exceeded the 150 MB request limit.',
    recoveryHint: 'Upload fewer or smaller images in the next batch.',
    retryable: false,
    actionType: 'choose_file',
  },
  session_image_limit_exceeded: {
    title: 'Session Image Limit Reached',
    message: 'This session has reached its maximum number of stored images.',
    recoveryHint: 'Start a new session to upload more documents.',
    retryable: false,
    actionType: 'new_session',
  },
  image_processing: {
    title: 'Image Currently Processing',
    message: 'This image is locked by an active batch scan and cannot be modified right now.',
    recoveryHint: 'Wait for the batch to finish or cancel it before retrying.',
    retryable: true,
    actionType: 'retry',
  },
  export_in_progress: {
    title: 'Export In Progress',
    message: 'This image is currently being read by an active export.',
    recoveryHint: 'Wait for the export to complete and try again.',
    retryable: true,
    actionType: 'retry',
  },
  duplicate_batch_image: {
    title: 'Duplicate Image in Batch',
    message: 'Each image can appear only once in a batch submission.',
    recoveryHint: 'Remove duplicate selections and submit the batch again.',
    retryable: false,
    actionType: 'choose_file',
  },
  no_retryable_items: {
    title: 'No Items to Retry',
    message: 'There are no failed or cancelled items eligible to retry in this batch.',
    recoveryHint: 'All items may already be completed or awaiting manual review.',
    retryable: false,
    actionType: 'none',
  },
  invalid_retry_items: {
    title: 'Invalid Retry Selection',
    message: 'One or more selected items are already completed or do not belong to this batch.',
    recoveryHint: 'Retry only failed or cancelled items.',
    retryable: false,
    actionType: 'none',
  },
  job_queue_full: {
    title: 'Processing Queue Full',
    message: 'The backend processing queue is temporarily at capacity.',
    recoveryHint: 'Wait a moment and retry submitting your batch.',
    retryable: true,
    actionType: 'retry',
  },
  job_queue_unavailable: {
    title: 'Processing Queue Unavailable',
    message: 'The backend worker queue is not currently accepting new jobs.',
    recoveryHint: 'Check backend status and retry shortly.',
    retryable: true,
    actionType: 'check_backend',
  },
  page_limit_exceeded: {
    title: 'Document Page Limit Reached',
    message: 'A document stack can hold at most 100 pages.',
    recoveryHint: 'Add fewer pages or start a new session for another document.',
    retryable: false,
    actionType: 'none',
  },
  duplicate_page_image: {
    title: 'Image Already in Pages',
    message: 'One or more selected images are already in the document page stack.',
    recoveryHint: 'Only unadded images can be appended to pages.',
    retryable: false,
    actionType: 'none',
  },
  page_not_found: {
    title: 'Page Not Found',
    message: 'The requested page is no longer in this session.',
    recoveryHint: 'Refresh the page stack and try again.',
    retryable: true,
    actionType: 'retry',
  },
  // Phase 8 Stage 5 multi-page export & page-operation error mappings.
  no_completed_pages: {
    title: 'No Completed Pages to Export',
    message: 'None of the selected pages or batch items have a completed scan ready for export.',
    recoveryHint: 'Run scanning on at least one page before exporting.',
    retryable: false,
    actionType: 'none',
  },
  ocr_not_available: {
    title: 'OCR Not Available',
    message: 'Searchable PDF export requires OCR (Phase 10), which is not available in this build.',
    recoveryHint: 'Choose standard PDF or ZIP export instead.',
    retryable: false,
    actionType: 'none',
  },
  export_too_large: {
    title: 'Export Too Large',
    message: 'The generated export exceeds the backend maximum allowed file size.',
    recoveryHint: 'Try fewer pages, 150 DPI, JPEG compression, or the Compact quality tier.',
    retryable: false,
    actionType: 'none',
  },
  invalid_naming_pattern: {
    title: 'Invalid Naming Pattern',
    message: 'The export naming pattern contains unsupported placeholders or unsafe characters.',
    recoveryHint: 'Use only {prefix}, {date}, {index}, or {index:03d} with standard characters.',
    retryable: false,
    actionType: 'none',
  },
  invalid_page_order: {
    title: 'Invalid Page Order',
    message: 'The submitted page order does not match the current pages in this session.',
    recoveryHint: 'Refresh the page stack and try reordering again.',
    retryable: true,
    actionType: 'retry',
  },
  invalid_rotation: {
    title: 'Invalid Rotation Angle',
    message: 'Page rotation must be a 90° increment (-90°, +90°, or 180°).',
    recoveryHint: 'Use the provided page rotation controls.',
    retryable: false,
    actionType: 'none',
  },
  duplicate_image_id: {
    title: 'Duplicate Image Selected',
    message: 'The same image was listed more than once in this page operation.',
    recoveryHint: 'Select each image only once and try again.',
    retryable: false,
    actionType: 'none',
  },
  duplicate_page_id: {
    title: 'Duplicate Page Selected',
    message: 'The same page was listed more than once in this page operation.',
    recoveryHint: 'Refresh the page stack and retry the action.',
    retryable: true,
    actionType: 'retry',
  },
  camera_permission_denied: {
    title: 'Camera Permission Denied',
    message: 'Camera access was blocked by your browser or operating system.',
    recoveryHint: 'Allow camera access in site settings, or use file upload instead.',
    retryable: false,
    actionType: 'choose_file',
  },
  camera_not_found: {
    title: 'No Camera Found',
    message: 'No compatible camera device was detected on this system.',
    recoveryHint: 'Connect a camera or use file upload instead.',
    retryable: false,
    actionType: 'choose_file',
  },
  camera_in_use: {
    title: 'Camera Unavailable',
    message: 'Your camera appears to be in use by another application or tab.',
    recoveryHint: 'Close other apps using the camera and retry, or use file upload instead.',
    retryable: true,
    actionType: 'retry',
  },
  camera_insecure_origin: {
    title: 'Secure Context Required for Camera',
    message: 'Browser camera access requires HTTPS or localhost.',
    recoveryHint: 'Open the app over HTTPS or localhost, or use file upload instead.',
    retryable: false,
    actionType: 'choose_file',
  },
  camera_unsupported: {
    title: 'Camera Not Supported',
    message: 'This browser does not expose camera capture APIs.',
    recoveryHint: 'Use a modern browser or select images with file upload instead.',
    retryable: false,
    actionType: 'choose_file',
  },
  camera_capture_failed: {
    title: 'Photo Capture Failed',
    message: 'Could not capture an image frame from the camera stream.',
    recoveryHint: 'Wait for the preview to stabilize and try again, or use file upload instead.',
    retryable: true,
    actionType: 'retry',
  },
  camera_stream_error: {
    title: 'Camera Error',
    message: 'An unexpected error occurred while starting the camera preview.',
    recoveryHint: 'Try reopening the camera or use file upload instead.',
    retryable: true,
    actionType: 'retry',
  },
}

function mapByStatus(status: number | null): CodeMapping {
  switch (status) {
    case 400:
      return {
        title: 'Invalid Request',
        message: 'The backend rejected the request format.',
        recoveryHint: 'Reload the page and try again.',
        retryable: false,
        actionType: 'retry',
      }
    case 401:
      return {
        title: 'Authentication Required',
        message: 'The backend requires valid credentials for this request.',
        recoveryHint: 'Confirm backend authentication configuration and retry.',
        retryable: false,
        actionType: 'check_backend',
      }
    case 403:
      return {
        title: 'Access Denied',
        message: 'The backend denied permission for this request.',
        recoveryHint: 'Verify origin settings and session ownership, then retry.',
        retryable: false,
        actionType: 'check_backend',
      }
    case 404:
      return {
        title: 'Resource Not Found',
        message: 'The requested session or image could not be found.',
        recoveryHint: 'Start a new session or upload your image again.',
        retryable: false,
        actionType: 'new_session',
      }
    case 409:
      return {
        title: 'Request Conflict',
        message: 'The resource state changed or is currently busy.',
        recoveryHint: 'Wait a moment and retry.',
        retryable: true,
        actionType: 'retry',
      }
    case 413:
      return {
        title: 'File Too Large',
        message: 'The uploaded file exceeds the allowed size limit.',
        recoveryHint: 'Resize or compress the image under 25 MB and try again.',
        retryable: false,
        actionType: 'choose_file',
      }
    case 415:
      return {
        title: 'Unsupported Media Type',
        message: 'Only JPEG, PNG, and WEBP images are currently supported.',
        recoveryHint: 'Select a valid JPEG, PNG, or WEBP image file.',
        retryable: false,
        actionType: 'choose_file',
      }
    case 422:
      return {
        title: 'Validation Failed',
        message: 'The backend could not process the submitted input.',
        recoveryHint: 'Check the file format and integrity, then try again.',
        retryable: false,
        actionType: 'choose_file',
      }
    case 429:
      return {
        title: 'Too Many Requests',
        message: 'The backend rate or capacity limit was reached.',
        recoveryHint: 'Wait a moment and try again.',
        retryable: true,
        actionType: 'retry',
      }
    case 502:
      return {
        title: 'Gateway Error',
        message: 'An invalid response was received from the backend server.',
        recoveryHint: 'Confirm the backend service is running and retry.',
        retryable: true,
        actionType: 'check_backend',
      }
    case 503:
      return {
        title: 'Service Unavailable',
        message: 'The backend service is temporarily unavailable.',
        recoveryHint: 'Check backend status and retry shortly.',
        retryable: true,
        actionType: 'check_backend',
      }
    case 504:
      return {
        title: 'Request Timed Out',
        message: 'The request exceeded the timeout limit.',
        recoveryHint: 'Retry the operation in a moment.',
        retryable: true,
        actionType: 'retry',
      }
    default:
      return {
        title: 'Request Failed',
        message: 'The operation could not be completed due to an unexpected error.',
        recoveryHint: 'Retry the action or check backend availability.',
        retryable: true,
        actionType: 'retry',
      }
  }
}

/**
 * Convert any thrown error into a structured, safe, user-facing message.
 */
export function mapApiErrorToUserMessage(error: unknown): UserErrorMessage {
  if (isApiErrorLike(error)) {
    if (error.isAborted && !error.isTimeout) {
      return {
        title: 'Cancelled',
        message: 'The request was cancelled.',
        recoveryHint: '',
        retryable: false,
        actionType: 'none',
        correlationId: error.correlationId,
        code: error.code,
      }
    }

    if (error.isTimeout) {
      return {
        title: 'Request Timed Out',
        message: 'The request took too long to receive a response from the backend.',
        recoveryHint: 'Check your connection and retry the operation.',
        retryable: true,
        actionType: 'retry',
        correlationId: error.correlationId,
        code: error.code || 'client_timeout',
      }
    }

    if (error.isNetworkError) {
      return {
        title: 'Cannot Reach Backend',
        message: 'Unable to connect to the configured Document Scanner backend.',
        recoveryHint: 'Confirm the backend service is running and accessible, then retry.',
        retryable: true,
        actionType: 'check_backend',
        correlationId: error.correlationId,
        code: error.code || 'network_error',
      }
    }

    const mapped = ERROR_CODE_MAP[error.code] ?? mapByStatus(error.status)
    return {
      title: mapped.title,
      message: mapped.message,
      recoveryHint: mapped.recoveryHint,
      retryable: mapped.retryable,
      actionType: mapped.actionType,
      correlationId: error.correlationId,
      code: error.code,
    }
  }

  return {
    title: 'Unexpected Error',
    message: 'Something went wrong while performing that action.',
    recoveryHint: 'Retry the action. If the issue persists, reload the page.',
    retryable: true,
    actionType: 'retry',
    correlationId: null,
    code: 'unknown_error',
  }
}
