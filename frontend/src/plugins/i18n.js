import { createI18n } from 'vue-i18n'

// Every folder under src/locales/<code>/ (and src/extensions/*/locales/<code>/)
// is a language. Adding one is just adding a folder with an index.js.
const coreLocales = import.meta.glob('@/locales/*/index.js', {
  eager: true,
  import: 'default',
})
const extensionLocales = import.meta.glob('@/extensions/*/locales/*/index.js', {
  eager: true,
  import: 'default',
})

const localeCode = (path) => path.match(/\/locales\/([^/]+)\/index\.js$/)[1]

const messages = {}
for (const [path, translations] of Object.entries(coreLocales)) {
  messages[localeCode(path)] = { ...translations }
}
// Merge extension translations over core translations
for (const [path, translations] of Object.entries(extensionLocales)) {
  const code = localeCode(path)
  messages[code] = Object.assign(messages[code] || {}, translations)
}

export const AVAILABLE_LANGUAGES = Object.keys(messages)

const FALLBACK_LANGUAGE = import.meta.env.VUE_APP_I18N_FALLBACK_LOCALE || 'en'
const LANGUAGE_STORAGE_KEY = 'language'

function readStoredLanguage() {
  try {
    return localStorage.getItem(LANGUAGE_STORAGE_KEY)
  } catch {
    return null
  }
}

// The language is fixed for the lifetime of the page: stores and components
// resolve many labels once, at creation. It is read from localStorage (the
// last applied user preference) so it is known before anything renders.
const storedLanguage = readStoredLanguage()
export const INITIAL_LANGUAGE = AVAILABLE_LANGUAGES.includes(storedLanguage)
  ? storedLanguage
  : import.meta.env.VUE_APP_I18N_LOCALE || 'en'

document.documentElement.lang = INITIAL_LANGUAGE

const instance = createI18n({
  legacy: false,
  locale: INITIAL_LANGUAGE,
  fallbackLocale: FALLBACK_LANGUAGE,
  warnHtmlMessage: false,
  messages,
})

/*
 * Persist the language preference and reload the page when it differs from
 * the one in use, so that every label is resolved again in the new language.
 * Unknown languages (no locale folder in this build) are ignored.
 */
export function applyLanguagePreference(language) {
  if (!AVAILABLE_LANGUAGES.includes(language)) {
    return false
  }
  try {
    localStorage.setItem(LANGUAGE_STORAGE_KEY, language)
  } catch {
    // Storage unavailable: the language still applies until the next reload.
  }
  if (language === instance.global.locale.value) {
    return false
  }
  window.location.reload()
  return true
}

export default instance
export const i18n = instance.global
