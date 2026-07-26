import { useRef } from 'react'
import { tabButtonId, tabPanelId } from './tabIds'

export interface TabDefinition {
  id: string
  label: string
}

/**
 * Minimal accessible tabs primitive: `role="tablist"` + roving-tabindex
 * `role="tab"` buttons. Callers render their own `role="tabpanel"` element
 * using `tabPanelId`/`tabButtonId` (from `./tabIds`) for the `id`/
 * `aria-labelledby` link. Visual style reuses the existing pill pattern
 * (see `PartidoPage`'s half-filter buttons / `TrendFilter`) rather than
 * introducing a new one.
 */
export function Tabs({
  tabs,
  activeId,
  onChange,
  size = 'default',
  idPrefix,
}: {
  tabs: TabDefinition[]
  activeId: string
  onChange: (id: string) => void
  size?: 'default' | 'sm'
  idPrefix: string
}) {
  const buttonRefs = useRef<Record<string, HTMLButtonElement | null>>({})

  function handleKeyDown(event: React.KeyboardEvent<HTMLButtonElement>, index: number) {
    if (event.key !== 'ArrowRight' && event.key !== 'ArrowLeft') return
    event.preventDefault()
    const delta = event.key === 'ArrowRight' ? 1 : -1
    const nextTab = tabs[(index + delta + tabs.length) % tabs.length]
    onChange(nextTab.id)
    buttonRefs.current[nextTab.id]?.focus()
  }

  const sizeClasses = size === 'sm' ? 'px-2.5 py-1 text-[10px]' : 'px-3 py-1.5 text-[11px]'

  return (
    <div role="tablist" className="flex gap-2 overflow-x-auto">
      {tabs.map((tab, index) => {
        const isActive = tab.id === activeId
        return (
          <button
            key={tab.id}
            ref={(el) => {
              buttonRefs.current[tab.id] = el
            }}
            id={tabButtonId(idPrefix, tab.id)}
            role="tab"
            type="button"
            aria-selected={isActive}
            aria-controls={tabPanelId(idPrefix, tab.id)}
            tabIndex={isActive ? 0 : -1}
            onClick={() => onChange(tab.id)}
            onKeyDown={(event) => handleKeyDown(event, index)}
            className={`shrink-0 whitespace-nowrap rounded-pill border font-bold uppercase tracking-[0.04em] ${sizeClasses} ${
              isActive ? 'border-accent bg-accent text-bg' : 'border-border-subtle text-text-secondary'
            }`}
          >
            {tab.label}
          </button>
        )
      })}
    </div>
  )
}
