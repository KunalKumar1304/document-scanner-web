export interface ShortcutGuideModalProps {
  open: boolean
  onClose: () => void
}

const SHORTCUTS = [
  { key: '+ / =', action: 'Zoom in' },
  { key: '-', action: 'Zoom out' },
  { key: '0', action: 'Fit to screen (100%)' },
  { key: 'R', action: 'Rotate +90° clockwise' },
  { key: 'Shift + R', action: 'Rotate −90° counter-clockwise' },
  { key: 'Ctrl/Cmd + Z', action: 'Undo corner edit' },
  { key: 'Ctrl/Cmd + Shift + Z', action: 'Redo corner edit' },
  { key: 'X', action: 'Reset corners to auto boundary' },
  { key: 'Ctrl/Cmd + Enter', action: 'Apply changes (save corners / scan)' },
  { key: 'Arrow keys (handle focused)', action: 'Nudge corner 1 px (Shift: 5 px)' },
  { key: '[ / Alt + ←', action: 'Previous page (multi-page edit)' },
  { key: '] / Alt + →', action: 'Next page (multi-page edit)' },
  { key: '?', action: 'Toggle this shortcut guide' },
  { key: 'Esc', action: 'Close dialog' },
] as const

/** Accessible keyboard shortcut guide dialog (SRS v1.3 F89). */
export default function ShortcutGuideModal({
  open,
  onClose,
}: ShortcutGuideModalProps) {
  if (!open) {
    return null
  }

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-labelledby="shortcut-guide-title"
      className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/50 p-4 backdrop-blur-xs"
      onClick={onClose}
    >
      <div
        className="w-full max-w-md rounded-xl border border-slate-300 bg-white p-5 shadow-xl dark:border-slate-700 dark:bg-slate-900"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-center justify-between gap-2">
          <h2
            id="shortcut-guide-title"
            className="text-base font-semibold text-slate-900 dark:text-slate-100"
          >
            Keyboard Shortcuts
          </h2>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close shortcut guide"
            className="rounded-md border border-slate-300 px-2 py-1 text-xs font-medium text-slate-700 hover:bg-slate-50 dark:border-slate-700 dark:text-slate-200 dark:hover:bg-slate-800"
          >
            Close
          </button>
        </div>

        <dl className="mt-4 divide-y divide-slate-200 text-xs dark:divide-slate-800">
          {SHORTCUTS.map(({ key, action }) => (
            <div key={key} className="flex items-center justify-between gap-4 py-2">
              <dt className="text-slate-600 dark:text-slate-300">{action}</dt>
              <dd className="shrink-0 rounded border border-slate-300 bg-slate-100 px-1.5 py-0.5 font-mono text-[11px] font-medium text-slate-800 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-100">
                {key}
              </dd>
            </div>
          ))}
        </dl>

        <p className="mt-3 text-[11px] text-slate-500 dark:text-slate-400">
          Shortcuts are automatically paused while typing in text or numeric inputs.
        </p>
      </div>
    </div>
  )
}
