export type Theme = 'light' | 'dark'

export const THEME_STORAGE_KEY = 'onside-theme'

/** Reads OS color-scheme preference; defaults to dark if it can't be evaluated. */
export function getSystemTheme(): Theme {
  try {
    return window.matchMedia('(prefers-color-scheme: light)').matches ? 'light' : 'dark'
  } catch {
    return 'dark'
  }
}

/** Stored theme if valid, else system preference. Never throws; defaults to dark. */
export function resolveInitialTheme(): Theme {
  try {
    const stored = localStorage.getItem(THEME_STORAGE_KEY)
    if (stored === 'light' || stored === 'dark') return stored
  } catch {
    return 'dark'
  }
  return getSystemTheme()
}

/** Reads the theme currently applied to <html>, falling back to resolution if unset. */
export function readAppliedTheme(): Theme {
  const applied = document.documentElement.dataset.theme
  return applied === 'light' || applied === 'dark' ? applied : resolveInitialTheme()
}

/** Applies the theme to <html> and persists it (best-effort; ignores storage errors). */
export function applyTheme(theme: Theme): void {
  document.documentElement.dataset.theme = theme
  try {
    localStorage.setItem(THEME_STORAGE_KEY, theme)
  } catch {
    // per-device persistence is best-effort
  }
}
