import { ref } from 'vue'

export const defaults = {
  words: 2000,
  theme: 'clean',
  count: 2,
  verify: true,
  fallback: true,
  author: '',
}
export type Preferences = typeof defaults

const storageKey = 'dream.preferences.v1'

export function readPreferences(): Preferences {
  try {
    return { ...defaults, ...JSON.parse(localStorage.getItem(storageKey) || '{}') }
  } catch {
    return { ...defaults }
  }
}

export const preferences = ref<Preferences>(readPreferences())

export function savePreferences(values: Preferences): void {
  localStorage.setItem(storageKey, JSON.stringify(values))
  preferences.value = { ...defaults, ...values }
}
