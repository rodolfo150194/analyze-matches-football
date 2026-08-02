import { useEffect, useMemo, useRef, useState } from 'react'
import { useSyncJob } from './SyncJobContext'
import { isSyncTerminal, type SyncJobStatus } from './types'

const STATUS_LABEL: Record<SyncJobStatus, string> = {
  pending: 'En cola',
  running: 'Sincronizando',
  completed: 'Completado',
  cancelled: 'Cancelado',
  failed: 'Error',
}

function statusDotClass(status: SyncJobStatus): string {
  switch (status) {
    case 'running':
      return 'bg-accent shadow-[0_0_10px_rgb(var(--color-accent))]'
    case 'completed':
      return 'bg-accent'
    case 'failed':
      return 'bg-loss'
    case 'cancelled':
      return 'bg-amber'
    default:
      return 'bg-text-muted'
  }
}

function statusTextClass(status: SyncJobStatus): string {
  switch (status) {
    case 'failed':
      return 'text-loss'
    case 'cancelled':
      return 'text-amber'
    case 'completed':
      return 'text-accent'
    default:
      return 'text-text-primary'
  }
}

/** Paints log lines by prefix so the console reads at a glance. */
function logLineClass(line: string): string {
  if (line.startsWith('[ERROR') || line.startsWith('Traceback')) return 'text-loss'
  if (line.startsWith('[FASE FALLIDA]') || line.startsWith('[ERROR GLOBAL]')) return 'text-loss'
  if (line.startsWith('===')) return 'font-semibold text-text-primary'
  if (line.includes('[SUCCESS]') || line.includes('finalizado')) return 'text-accent'
  if (line.startsWith('[WARN') || line.includes('Cancelado por')) return 'text-amber'
  return 'text-text-secondary'
}

function ChevronIcon({ expanded }: { expanded: boolean }) {
  return (
    <svg
      width="14"
      height="14"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="2"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      className={`transition-transform duration-200 ${expanded ? 'rotate-180' : ''}`}
    >
      <path d="m6 9 6 6 6-6" />
    </svg>
  )
}

function CloseIcon() {
  return (
    <svg
      width="12"
      height="12"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="2"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      <path d="M18 6 6 18M6 6l12 12" />
    </svg>
  )
}

/**
 * Floating sync console, fixed bottom-right (sdd/data-sync-button).
 *
 * Collapsed: a slim status bar — status dot, current phase, percentage, and a
 * thin progress bar. Expanded: the same header plus a scrollable log terminal
 * (auto-scrolls to the newest line), with Cancel while running and Close on
 * terminal states. Renders nothing when no job is tracked.
 */
export function SyncDock() {
  const { job, isRunning, cancelSync, dismissSync } = useSyncJob()
  const [expanded, setExpanded] = useState(false)
  // Optimistic state: the cancel POST can take a moment; show immediate
  // feedback instead of leaving the button idle until the next poll.
  const [cancelling, setCancelling] = useState(false)
  const logRef = useRef<HTMLDivElement>(null)

  // Cap the rendered log to the last 500 lines: a multi-hour sync can
  // accumulate thousands, and re-rendering all of them every 2s poll is
  // wasteful. The backend keeps the full text; only the tail is drawn.
  const MAX_LOG_LINES = 500
  const logs = useMemo(() => {
    if (job === null) return []
    return job.logs.split('\n').filter((line) => line.trim() !== '').slice(-MAX_LOG_LINES)
  }, [job])

  // Auto-expand when a job appears; auto-scroll the log while expanded.
  useEffect(() => {
    if (job !== null) setExpanded(true)
  }, [job?.id]) // eslint-disable-line react-hooks/exhaustive-deps

  // Clear the optimistic cancelling state once the backend reflects it.
  useEffect(() => {
    if (job !== null && isSyncTerminal(job.status)) setCancelling(false)
  }, [job?.status]) // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    if (expanded && logRef.current) {
      logRef.current.scrollTop = logRef.current.scrollHeight
    }
  }, [expanded, logs.length])

  if (job === null) return null

  const status = job.status
  const percent = Math.max(0, Math.min(100, job.progress_percentage))
  const step = job.current_step || (isRunning ? 'Preparando fases…' : STATUS_LABEL[status])

  return (
    <div
      className="fixed bottom-4 right-4 z-[80] w-[min(92vw,340px)] overflow-hidden rounded-card border border-border-strong bg-panel/95 shadow-[0_12px_40px_-12px_rgb(0_0_0/0.5)] backdrop-blur"
      aria-label="Consola de sincronización de datos"
    >
      {/* Visually-hidden live region: announces only status/progress changes
          (the expanded log terminal is NOT inside it — dumping thousands of
          log lines into a live region would be screen-reader noise). */}
      <span className="sr-only" role="status" aria-live="polite">
        {STATUS_LABEL[status]}, {percent} por ciento
      </span>
      {/* Header row — always visible */}
      <div className="flex items-center gap-2.5 border-b border-border-subtle px-4 py-3">
        <span
          className={`h-2 w-2 shrink-0 rounded-full ${statusDotClass(status)} ${isRunning ? 'animate-pulse' : ''}`}
          aria-hidden="true"
        />
        <div className="min-w-0 flex-1">
          <p className="text-[10px] font-bold uppercase tracking-[0.14em] text-text-muted">
            Actualización de datos
          </p>
          <p className={`truncate font-display text-[13px] font-semibold leading-tight ${statusTextClass(status)}`}>
            {STATUS_LABEL[status]}
          </p>
        </div>
        <span className="font-display text-sm font-bold tabular-nums text-text-primary">{percent}%</span>
        <button
          type="button"
          onClick={() => setExpanded((v) => !v)}
          aria-expanded={expanded}
          aria-label={expanded ? 'Ocultar logs' : 'Ver logs'}
          className="rounded-pill border border-border-subtle p-1.5 text-text-secondary transition-colors hover:border-border-strong hover:text-text-primary"
        >
          <ChevronIcon expanded={expanded} />
        </button>
      </div>

      {/* Progress bar — full width under the header */}
      <div className="h-[3px] w-full bg-panel-alt" aria-hidden="true">
        <div
          className={`h-full bg-accent transition-[width] duration-500 ease-out ${isRunning ? 'sync-progress-active' : ''}`}
          style={{ width: `${percent}%` }}
        />
      </div>

      {/* Step caption */}
      <div className="flex items-center gap-2 px-4 pt-2.5">
        <p className="truncate text-[11px] text-text-secondary">{step}</p>
      </div>

      {/* Failed jobs surface the server's error_message directly (spec: it
          must be visible in the dock, not only inside the log tail). */}
      {status === 'failed' && job.error_message && (
        <p className="px-4 pt-1.5 text-[11px] leading-snug text-loss">{job.error_message}</p>
      )}

      {/* Expandable log terminal */}
      {expanded && (
        <div className="flex flex-col">
          <div
            ref={logRef}
            className="scrollbar-theme mt-2 max-h-52 overflow-y-auto border-t border-border-subtle bg-panel-alt/60 px-4 py-2.5 font-mono text-[11px] leading-[1.55]"
          >
            {logs.length === 0 ? (
              <p className="text-text-muted">Sin logs todavía…</p>
            ) : (
              logs.map((line, index) => (
                <p key={index} className={`whitespace-pre-wrap break-words ${logLineClass(line)}`}>
                  {line}
                </p>
              ))
            )}
          </div>
          <div className="flex items-center justify-end gap-2 border-t border-border-subtle px-4 py-2.5">
            {isRunning ? (
              <button
                type="button"
                onClick={() => {
                  setCancelling(true)
                  // .catch (not .finally): a rejected promise must not become
                  // an unhandled rejection; on success the poll reflects the
                  // terminal status and the effect above clears cancelling.
                  void cancelSync().catch(() => setCancelling(false))
                }}
                disabled={cancelling}
                className="rounded-pill border border-border-strong px-3 py-1.5 text-[11px] font-bold uppercase tracking-[0.06em] text-text-primary transition-colors hover:border-loss hover:text-loss disabled:cursor-not-allowed disabled:opacity-60"
              >
                {cancelling ? 'Cancelando…' : 'Cancelar'}
              </button>
            ) : (
              <button
                type="button"
                onClick={dismissSync}
                className="flex items-center gap-1.5 rounded-pill border border-border-strong px-3 py-1.5 text-[11px] font-bold uppercase tracking-[0.06em] text-text-primary transition-colors hover:border-border-subtle hover:text-text-secondary"
              >
                <CloseIcon />
                Cerrar
              </button>
            )}
          </div>
        </div>
      )}
    </div>
  )
}
