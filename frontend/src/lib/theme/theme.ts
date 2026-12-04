import { useCallback, useSyncExternalStore } from 'react'

/** Theme preference: an explicit choice, or follow the operating system. */
export type ThemePreference = 'light' | 'dark' | 'system'
const KEY = 'cpa-theme'
const listeners = new Set<() => void>()

function storedPreference(): ThemePreference {
  try {
    const v = window.localStorage.getItem(KEY)
    return v === 'light' || v === 'dark' ? v : 'system'
  } catch {
    return 'system' // private mode / blocked storage: just follow the OS
  }
}

function systemDark(): boolean {
  return typeof window.matchMedia === 'function' && window.matchMedia('(prefers-color-scheme: dark)').matches
}

/** Resolve and apply the theme to <html> (also run inline in index.html before first paint). */
export function applyTheme(pref: ThemePreference = storedPreference()): 'light' | 'dark' {
  const resolved = pref === 'system' ? (systemDark() ? 'dark' : 'light') : pref
  document.documentElement.classList.toggle('dark', resolved === 'dark')
  return resolved
}

export function setThemePreference(pref: ThemePreference): void {
  try {
    if (pref === 'system') window.localStorage.removeItem(KEY)
    else window.localStorage.setItem(KEY, pref)
  } catch {
    /* storage unavailable: the choice lasts for this page only */
  }
  applyTheme(pref)
  listeners.forEach((l) => l())
}

function subscribe(cb: () => void): () => void {
  listeners.add(cb)
  const mq = typeof window.matchMedia === 'function' ? window.matchMedia('(prefers-color-scheme: dark)') : null
  const onSystem = () => {
    if (storedPreference() === 'system') applyTheme('system')
    cb()
  }
  mq?.addEventListener?.('change', onSystem)
  return () => {
    listeners.delete(cb)
    mq?.removeEventListener?.('change', onSystem)
  }
}

export function useTheme(): { preference: ThemePreference; resolved: 'light' | 'dark'; setPreference: (p: ThemePreference) => void } {
  const preference = useSyncExternalStore(subscribe, storedPreference, () => 'system' as ThemePreference)
  const resolved = useSyncExternalStore(
    subscribe,
    () => (document.documentElement.classList.contains('dark') ? 'dark' : 'light'),
    () => 'light' as const,
  )
  const setPreference = useCallback((p: ThemePreference) => setThemePreference(p), [])
  return { preference, resolved, setPreference }
}
