import { useEffect, useState } from 'react'

export type ThemePreference = 'dark' | 'light' | 'system'
export type ResolvedTheme = 'dark' | 'light'

const STORAGE_KEY = 'trackemcam.theme'

export function loadThemePreference(): ThemePreference {
  try {
    const val = localStorage.getItem(STORAGE_KEY)
    if (val === 'dark' || val === 'light' || val === 'system') return val
  } catch {
    // ignore storage errors
  }
  return 'dark'
}

export function resolveTheme(pref: ThemePreference): ResolvedTheme {
  if (pref === 'dark' || pref === 'light') return pref
  if (typeof window !== 'undefined' && window.matchMedia('(prefers-color-scheme: dark)').matches) {
    return 'dark'
  }
  return 'light'
}

export function applyThemeToDocument(resolved: ResolvedTheme): void {
  document.documentElement.setAttribute('data-theme', resolved)
  const existing = document.querySelectorAll('link[rel="icon"]')
  existing.forEach((el) => {
    const link = el as HTMLLinkElement
    if (!link.media) {
      link.href = resolved === 'dark' ? '/brand/favicon-dark-64.png' : '/brand/favicon-64.png'
    }
  })
}

export function useTheme() {
  const [preference, setPreference] = useState<ThemePreference>(() => loadThemePreference())
  const [resolved, setResolved] = useState<ResolvedTheme>(() => resolveTheme(loadThemePreference()))

  useEffect(() => {
    try {
      localStorage.setItem(STORAGE_KEY, preference)
    } catch {
      // ignore storage errors
    }
    const next = resolveTheme(preference)
    setResolved(next)
    applyThemeToDocument(next)

    if (preference !== 'system') return
    const mq = window.matchMedia('(prefers-color-scheme: dark)')
    const onChange = () => {
      const r = mq.matches ? 'dark' : 'light'
      setResolved(r)
      applyThemeToDocument(r)
    }
    mq.addEventListener('change', onChange)
    return () => mq.removeEventListener('change', onChange)
  }, [preference])

  return { preference, setPreference, resolved }
}
