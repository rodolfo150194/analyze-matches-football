import { useState } from 'react'
import { useSyncJob } from './SyncJobContext'

function RefreshIcon({ spinning }: { spinning: boolean }) {
  return (
    <svg
      width="14"
      height="14"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.8"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      className={spinning ? 'animate-spin' : ''}
    >
      <path d="M21 12a9 9 0 1 1-2.64-6.36" />
      <path d="M21 3v6h-6" />
    </svg>
  )
}

/**
 * Header trigger for the manual full sync (sdd/data-sync-button). Disabled
 * while a job is running; failure surfaces in the SyncDock, so no inline error
 * state is needed here.
 */
export function SyncButton() {
  const { isRunning, startSync } = useSyncJob()
  const [failed, setFailed] = useState(false)

  async function handleClick() {
    try {
      setFailed(false)
      await startSync()
    } catch {
      setFailed(true)
    }
  }

  return (
    <button
      type="button"
      onClick={() => void handleClick()}
      disabled={isRunning}
      title={failed ? 'No se pudo iniciar la sincronización' : 'Actualizar todos los datos'}
      className="flex items-center gap-2 whitespace-nowrap rounded-pill border border-border-strong bg-transparent px-[18px] py-2.5 text-xs font-bold uppercase tracking-[0.03em] text-text-primary transition-colors hover:border-accent hover:text-accent disabled:cursor-not-allowed disabled:opacity-50"
    >
      <RefreshIcon spinning={isRunning} />
      {isRunning ? 'Sincronizando' : 'Sincronizar'}
    </button>
  )
}
