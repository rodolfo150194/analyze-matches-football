import { useEffect, useRef, type ReactNode } from 'react'
import { createPortal } from 'react-dom'

interface ModalProps {
  /** Dialog title; also used as the accessible name. */
  title: string
  /** Called on Escape, backdrop click, or the close button. */
  onClose: () => void
  children: ReactNode
  /** Tailwind max-width class for the dialog panel (default 'max-w-2xl'). */
  maxWidth?: string
}

/**
 * Generic accessible dialog, portaled to <body> so no ancestor transform
 * (e.g. a rise-in animation) can turn its `fixed` overlay into a
 * section-relative one. Closes on Escape or backdrop click, focuses the
 * close button on open, restores focus to the trigger on close, and locks
 * body scroll while open.
 */
export function Modal({ title, onClose, children, maxWidth = 'max-w-2xl' }: ModalProps) {
  const closeButtonRef = useRef<HTMLButtonElement>(null)
  const triggerRef = useRef<HTMLElement | null>(null)

  useEffect(() => {
    // Capture the trigger only on first mount — a parent re-render while open
    // (new onClose identity) must not re-capture the close button as the
    // focus-restore target.
    if (triggerRef.current === null) {
      triggerRef.current = document.activeElement as HTMLElement | null
    }
    const onKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape') onClose()
    }
    window.addEventListener('keydown', onKey)
    document.body.style.overflow = 'hidden'
    closeButtonRef.current?.focus()
    return () => {
      window.removeEventListener('keydown', onKey)
      document.body.style.overflow = ''
      triggerRef.current?.focus()
    }
  }, [onClose])

  return createPortal(
    <div className="fixed inset-0 z-50 flex items-center justify-center p-4">
      <div className="absolute inset-0 bg-black/60" onClick={onClose} aria-hidden="true" />
      <div
        role="dialog"
        aria-modal="true"
        aria-label={title}
        className={`relative flex max-h-[80vh] w-full ${maxWidth} flex-col overflow-hidden rounded-card border border-border-strong bg-panel shadow-2xl`}
      >
        <div className="flex items-center justify-between gap-4 border-b border-border-subtle px-5 py-4">
          <h3 className="font-display text-base font-bold">{title}</h3>
          <button
            ref={closeButtonRef}
            type="button"
            onClick={onClose}
            aria-label="Cerrar"
            className="rounded-pill border border-border-subtle px-2.5 py-1 text-[11px] font-bold text-text-secondary transition-colors hover:border-border-strong hover:text-text-primary"
          >
            ✕
          </button>
        </div>
        <div className="overflow-y-auto">{children}</div>
      </div>
    </div>,
    document.body,
  )
}
