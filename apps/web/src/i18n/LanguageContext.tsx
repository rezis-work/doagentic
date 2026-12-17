import { createContext, useContext, useEffect, useState, type ReactNode } from 'react'
import { translations, type Lang, type TranslationKey } from './translations'

const LANG_KEY = 'do_agentic_lang'

export function getStoredLang(): Lang {
  try {
    const saved = localStorage.getItem(LANG_KEY)
    if (saved === 'ka' || saved === 'en') return saved
    if (typeof navigator !== 'undefined' && navigator.language?.toLowerCase().startsWith('ka')) {
      return 'ka'
    }
  } catch {
    // ignore
  }
  return 'en'
}

interface LanguageContextValue {
  lang: Lang
  setLang: (lang: Lang) => void
  t: (key: TranslationKey) => string
}

const LanguageContext = createContext<LanguageContextValue>({
  lang: 'en',
  setLang: () => {},
  t: (key) => translations.en[key],
})

export function LanguageProvider({ children }: { children: ReactNode }) {
  const [lang, setLangState] = useState<Lang>(() => getStoredLang())

  const setLang = (next: Lang) => {
    setLangState(next)
    try {
      localStorage.setItem(LANG_KEY, next)
    } catch {
      // ignore
    }
  }

  useEffect(() => {
    document.documentElement.lang = lang
  }, [lang])

  const t = (key: TranslationKey): string => translations[lang][key]

  return (
    <LanguageContext.Provider value={{ lang, setLang, t }}>
      {children}
    </LanguageContext.Provider>
  )
}

export function useI18n() {
  return useContext(LanguageContext)
}

export function LanguageToggle() {
  const { lang, setLang } = useI18n()
  return (
    <div
      role="group"
      aria-label="Language switch"
      className="inline-flex items-center rounded-full border border-white/[0.1] bg-[#12141A] p-0.5 text-[11px] font-medium"
    >
      <button
        type="button"
        onClick={() => setLang('en')}
        className={`rounded-full px-2 py-0.5 transition ${
          lang === 'en' ? 'bg-[#F4F2EC] text-[#0B0C0F]' : 'text-zinc-400 hover:text-zinc-200'
        }`}
      >
        EN
      </button>
      <button
        type="button"
        onClick={() => setLang('ka')}
        className={`rounded-full px-2 py-0.5 transition ${
          lang === 'ka' ? 'bg-[#F4F2EC] text-[#0B0C0F]' : 'text-zinc-400 hover:text-zinc-200'
        }`}
      >
        ქარ
      </button>
    </div>
  )
}
