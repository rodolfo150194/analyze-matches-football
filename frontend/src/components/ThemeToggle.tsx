import { useState } from 'react'
import { applyTheme, readAppliedTheme, type Theme } from '../app/theme'

const TOGGLE_LABEL: Record<Theme, string> = {
  dark: 'Cambiar a tema claro',
  light: 'Cambiar a tema oscuro',
}

function SunIcon() {
  return (
    <svg
      width="16"
      height="16"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.5"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      <circle cx="12" cy="12" r="4" />
      <path d="M12 2v2M12 20v2M4.93 4.93l1.41 1.41M17.66 17.66l1.41 1.41M2 12h2M20 12h2M6.34 17.66l-1.41 1.41M19.07 4.93l-1.41 1.41" />
    </svg>
  )
}

function MoonIcon() {
  return (
    <svg
      width="16"
      height="16"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.5"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      <path d="M21 12.79A9 9 0 1 1 11.21 3 7 7 0 0 0 21 12.79Z" />
    </svg>
  )
}

/** Icon-only toggle; the icon shown is the theme a click switches TO, not the current one. */
export function ThemeToggle() {
  const [theme, setTheme] = useState<Theme>(() => readAppliedTheme())

  function handleClick() {
    const next: Theme = theme === 'dark' ? 'light' : 'dark'
    applyTheme(next)
    setTheme(next)
  }

  return (
    <button
      type="button"
      onClick={handleClick}
      aria-label={TOGGLE_LABEL[theme]}
      className="rounded-pill border border-border-strong bg-transparent px-3 py-2.5 text-text-primary"
    >
      {theme === 'dark' ? <SunIcon /> : <MoonIcon />}
    </button>
  )
}
