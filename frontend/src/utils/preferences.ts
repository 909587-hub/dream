export const defaults = { words: 2000, theme: 'clean', count: 2, verify: true, threshold: 85, fallback: true }
const storageKey = 'dream.preferences.v1'

export function readPreferences(): typeof defaults {
  try {
    return { ...defaults, ...JSON.parse(localStorage.getItem(storageKey) || '{}') }
  } catch {
    return { ...defaults }
  }
}

export function savePreferences(values: typeof defaults): void {
  localStorage.setItem(storageKey, JSON.stringify(values))
}
