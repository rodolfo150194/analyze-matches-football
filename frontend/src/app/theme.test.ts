import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import {
  applyTheme,
  getSystemTheme,
  readAppliedTheme,
  resolveInitialTheme,
  THEME_STORAGE_KEY,
} from './theme'

function stubMatchMedia(matches: boolean) {
  window.matchMedia = vi.fn().mockImplementation((query: string) => ({
    matches,
    media: query,
    onchange: null,
    addListener: vi.fn(),
    removeListener: vi.fn(),
    addEventListener: vi.fn(),
    removeEventListener: vi.fn(),
    dispatchEvent: vi.fn(),
  }))
}

beforeEach(() => {
  localStorage.clear()
  document.documentElement.removeAttribute('data-theme')
})

afterEach(() => {
  vi.restoreAllMocks()
})

describe('getSystemTheme', () => {
  it('returns light when the OS prefers light', () => {
    stubMatchMedia(true)
    expect(getSystemTheme()).toBe('light')
  })

  it('returns dark when the OS prefers dark', () => {
    stubMatchMedia(false)
    expect(getSystemTheme()).toBe('dark')
  })
})

describe('resolveInitialTheme', () => {
  it('returns the stored theme when it is "light"', () => {
    localStorage.setItem(THEME_STORAGE_KEY, 'light')
    stubMatchMedia(false)
    expect(resolveInitialTheme()).toBe('light')
  })

  it('returns the stored theme when it is "dark"', () => {
    localStorage.setItem(THEME_STORAGE_KEY, 'dark')
    stubMatchMedia(true)
    expect(resolveInitialTheme()).toBe('dark')
  })

  it('falls back to the system theme when nothing is stored and OS prefers light', () => {
    stubMatchMedia(true)
    expect(resolveInitialTheme()).toBe('light')
  })

  it('falls back to the system theme when nothing is stored and OS prefers dark', () => {
    stubMatchMedia(false)
    expect(resolveInitialTheme()).toBe('dark')
  })

  it('falls back to the system theme when the stored value is invalid', () => {
    localStorage.setItem(THEME_STORAGE_KEY, 'purple')
    stubMatchMedia(true)
    expect(resolveInitialTheme()).toBe('light')
  })

  it('defaults to dark without throwing when localStorage throws', () => {
    stubMatchMedia(true)
    vi.spyOn(Storage.prototype, 'getItem').mockImplementation(() => {
      throw new Error('SecurityError')
    })
    expect(() => resolveInitialTheme()).not.toThrow()
    expect(resolveInitialTheme()).toBe('dark')
  })
})

describe('applyTheme', () => {
  it('sets the dataset.theme attribute on <html>', () => {
    applyTheme('light')
    expect(document.documentElement.dataset.theme).toBe('light')
  })

  it('persists the theme to localStorage', () => {
    applyTheme('dark')
    expect(localStorage.getItem(THEME_STORAGE_KEY)).toBe('dark')
  })
})

describe('readAppliedTheme', () => {
  it('reads the currently applied dataset.theme value', () => {
    document.documentElement.dataset.theme = 'light'
    expect(readAppliedTheme()).toBe('light')
  })

  it('falls back to resolveInitialTheme when nothing is applied yet', () => {
    stubMatchMedia(false)
    expect(readAppliedTheme()).toBe('dark')
  })
})
