import { useEffect, useState } from 'react'

export type Theme = 'light' | 'dark'

const STORAGE_KEY = 'argus_theme'

function readInitialTheme(): Theme {
  // index.html's inline script already set this attribute before React
  // mounted, to avoid a flash of the wrong theme - read it back rather than
  // re-deriving from localStorage/matchMedia so the two never disagree.
  const attr = document.documentElement.getAttribute('data-theme')
  return attr === 'dark' ? 'dark' : 'light'
}

// Shared by ThemeToggle (sidebar icon) and SettingsPage (labeled control) so
// both stay in sync without a page reload.
export function useTheme(): [Theme, (theme: Theme) => void] {
  const [theme, setTheme] = useState<Theme>(readInitialTheme)

  useEffect(() => {
    document.documentElement.setAttribute('data-theme', theme)
    localStorage.setItem(STORAGE_KEY, theme)
  }, [theme])

  return [theme, setTheme]
}
