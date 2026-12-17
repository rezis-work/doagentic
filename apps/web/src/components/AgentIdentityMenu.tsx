import { useState } from 'react'
import {
  Check,
  Copy,
  KeyRound,
  LogOut,
  RefreshCw,
  ShieldCheck,
  Sparkles,
  Wand2,
} from 'lucide-react'
import { motion, AnimatePresence } from 'motion/react'
import { api, type UserProfile } from '../api/client'
import { useI18n } from '../i18n/LanguageContext'

interface AgentIdentityMenuProps {
  user: UserProfile
  onLock: () => void
}

export function AgentIdentityMenu({ user, onLock }: AgentIdentityMenuProps) {
  const { t } = useI18n()
  const [open, setOpen] = useState(false)

  // Living Secret Prompt editor
  const [handleInput, setHandleInput] = useState(user.handle || '')
  const [promptInput, setPromptInput] = useState('')
  const [savingPrompt, setSavingPrompt] = useState(false)
  const [promptSavedMsg, setPromptSavedMsg] = useState<string | null>(null)
  const [currentHandle, setCurrentHandle] = useState(user.handle || '')

  // Backup PQ key rotation
  const [customCode, setCustomCode] = useState('')
  const [updating, setUpdating] = useState(false)
  const [savedCode, setSavedCode] = useState<string | null>(null)
  const [errorMsg, setErrorMsg] = useState<string | null>(null)
  const [copied, setCopied] = useState(false)

  const saveSecretPrompt = async () => {
    if (promptInput.trim().length < 8 || savingPrompt) return
    setSavingPrompt(true)
    setErrorMsg(null)
    setPromptSavedMsg(null)
    try {
      const res = await api.updateSecretPrompt(
        promptInput.trim(),
        handleInput.trim() || undefined,
      )
      if (res.handle) {
        setCurrentHandle(res.handle)
        try {
          localStorage.setItem('do_agentic_last_handle', res.handle)
        } catch {
          // ignore
        }
      }
      setPromptSavedMsg(res.agent_reply)
      setPromptInput('')
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : 'Could not update secret prompt')
    } finally {
      setSavingPrompt(false)
    }
  }

  const updateCode = async (useCustom: boolean) => {
    setUpdating(true)
    setErrorMsg(null)
    try {
      const res = await api.rotateCode(useCustom ? customCode.trim() : undefined)
      setSavedCode(res.agent_code)
      if (useCustom) setCustomCode('')
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : 'Could not update code')
    } finally {
      setUpdating(false)
    }
  }

  const copySavedCode = async () => {
    if (!savedCode) return
    try {
      await navigator.clipboard.writeText(savedCode)
      setCopied(true)
      setTimeout(() => setCopied(false), 1500)
    } catch {
      // ignore
    }
  }

  return (
    <div className="relative">
      <button
        type="button"
        onClick={() => {
          const next = !open
          setOpen(next)
          setErrorMsg(null)
          if (next && !promptInput) {
            api
              .getSecretPrompt()
              .then((res) => {
                if (res.secret_prompt) setPromptInput(res.secret_prompt)
                if (res.handle) setCurrentHandle(res.handle)
              })
              .catch(() => {})
          }
        }}
        className="inline-flex items-center gap-1.5 rounded-full border border-white/[0.1] bg-[#13151B] px-3 py-1.5 text-xs font-medium text-[#F4F2EC] transition hover:border-amber-300/35"
      >
        <Sparkles className="h-3 w-3 text-amber-300" />
        <span className="max-w-[90px] truncate">{user.agent_name}</span>
        <span className="hidden text-zinc-600 sm:inline">·</span>
        <span className="hidden max-w-[90px] truncate text-zinc-300 sm:inline">
          {currentHandle ? `@${currentHandle}` : user.display_name}
        </span>
      </button>

      <AnimatePresence>
        {open && (
          <>
            <div
              className="fixed inset-0 z-40 bg-black/40 sm:bg-transparent"
              onClick={() => setOpen(false)}
            />
            <motion.div
              initial={{ opacity: 0, y: 6, scale: 0.97 }}
              animate={{ opacity: 1, y: 0, scale: 1 }}
              exit={{ opacity: 0, y: 4, scale: 0.97 }}
              className="fixed top-[max(4.25rem,calc(env(safe-area-inset-top)+3.75rem))] right-3.5 left-3.5 z-50 max-h-[80dvh] overflow-y-auto rounded-2xl border border-white/10 bg-[#141720] p-4 shadow-2xl sm:absolute sm:top-auto sm:right-0 sm:left-auto sm:mt-2 sm:w-84"
            >
              <div className="flex items-center justify-between">
                <p className="font-mono text-[10px] uppercase tracking-widest text-zinc-500">
                  {t('private_session')}
                </p>
                <span
                  title={user.crypto_suite || 'Post-Quantum Verified'}
                  className="inline-flex items-center gap-1 rounded-full border border-emerald-400/25 bg-emerald-400/10 px-2 py-0.5 font-mono text-[9px] font-medium text-emerald-300"
                >
                  <ShieldCheck className="h-2.5 w-2.5" />
                  PQ · ML-DSA-65
                </span>
              </div>

              <p className="mt-1.5 text-xs text-zinc-300">
                <strong className="text-[#F4F2EC]">{user.agent_name}</strong> {t('serving_text')}{' '}
                <strong className="text-amber-200">
                  {currentHandle ? `@${currentHandle}` : user.display_name}
                </strong>{' '}
                {t('isolated_memory')}
              </p>

              {/* Living Secret Prompt Editor */}
              <div className="mt-3.5 rounded-xl border border-amber-300/20 bg-[#0D0F15] p-3">
                <p className="flex items-center gap-1.5 font-mono text-[10px] uppercase tracking-wider text-amber-200">
                  <Wand2 className="h-3 w-3 text-amber-300" />
                  {t('lp_menu_title')}
                </p>

                {!currentHandle && (
                  <input
                    type="text"
                    value={handleInput}
                    onChange={(e) => setHandleInput(e.target.value)}
                    placeholder={`@${t('lp_handle_ph')}`}
                    className="mt-2 w-full rounded-lg border border-white/10 bg-[#141720] px-2.5 py-1.5 text-xs text-[#F4F2EC] placeholder:text-zinc-600 focus:border-amber-300/45 focus:outline-none"
                  />
                )}

                <textarea
                  value={promptInput}
                  onChange={(e) => setPromptInput(e.target.value)}
                  rows={2}
                  placeholder={t('lp_menu_ph')}
                  className="mt-2 w-full resize-none rounded-lg border border-white/10 bg-[#141720] px-2.5 py-1.5 text-xs text-[#F4F2EC] placeholder:text-zinc-600 focus:border-amber-300/45 focus:outline-none"
                />

                <button
                  type="button"
                  disabled={savingPrompt || promptInput.trim().length < 8}
                  onClick={() => void saveSecretPrompt()}
                  className="mt-2 flex w-full items-center justify-center gap-1.5 rounded-lg bg-amber-300 px-3 py-1.5 text-[11px] font-semibold text-[#0B0C0F] transition hover:bg-amber-200 disabled:opacity-40"
                >
                  <Wand2 className="h-3 w-3" />
                  <span>{t('lp_menu_save')}</span>
                </button>

                {promptSavedMsg && (
                  <p className="mt-2 break-words text-[11px] text-emerald-300">
                    ✓ {promptSavedMsg}
                  </p>
                )}
              </div>

              {/* Backup PQ Recovery Key */}
              <div className="mt-3 rounded-xl border border-white/[0.08] bg-[#0D0F15] p-3">
                <p className="flex items-center gap-1.5 font-mono text-[10px] uppercase tracking-wider text-zinc-400">
                  <KeyRound className="h-3 w-3 text-zinc-400" />
                  {t('update_secret_code')}
                </p>

                <div className="mt-2 flex items-center gap-1.5">
                  <input
                    type="text"
                    value={customCode}
                    onChange={(e) => setCustomCode(e.target.value)}
                    onKeyDown={(e) => {
                      if (e.key === 'Enter' && customCode.trim()) void updateCode(true)
                    }}
                    placeholder={t('update_code_ph')}
                    className="min-w-0 flex-1 rounded-lg border border-white/10 bg-[#141720] px-2.5 py-1.5 text-xs text-[#F4F2EC] placeholder:text-zinc-600 focus:border-amber-300/45 focus:outline-none"
                  />
                  <button
                    type="button"
                    disabled={updating || customCode.trim().length < 6}
                    onClick={() => void updateCode(true)}
                    className="shrink-0 rounded-lg border border-white/15 bg-white/[0.07] px-2.5 py-1.5 text-[11px] font-semibold text-[#F4F2EC] transition hover:bg-white/[0.15] disabled:opacity-40"
                  >
                    {t('save')}
                  </button>
                </div>

                <button
                  type="button"
                  disabled={updating}
                  onClick={() => void updateCode(false)}
                  className="mt-2 flex w-full items-center justify-center gap-1.5 rounded-lg border border-white/[0.08] bg-white/[0.03] px-2.5 py-1.5 text-[11px] font-medium text-zinc-300 transition hover:border-amber-300/35 hover:text-amber-100 disabled:opacity-50"
                >
                  <RefreshCw className={`h-3 w-3 ${updating ? 'animate-spin text-amber-300' : ''}`} />
                  <span>{t('mint_random_pq')}</span>
                </button>

                {savedCode && (
                  <div className="mt-2.5 rounded-lg border border-emerald-400/25 bg-emerald-400/[0.06] p-2.5">
                    <p className="font-mono text-[9px] uppercase text-emerald-300">
                      {t('updated_pq_label')}
                    </p>
                    <div className="mt-1 flex items-center justify-between gap-2">
                      <code className="truncate font-mono text-xs text-amber-200 select-all">
                        {savedCode}
                      </code>
                      <button
                        type="button"
                        onClick={() => void copySavedCode()}
                        className="rounded-md p-1 text-zinc-300 hover:bg-white/10"
                      >
                        {copied ? (
                          <Check className="h-3.5 w-3.5 text-emerald-400" />
                        ) : (
                          <Copy className="h-3.5 w-3.5" />
                        )}
                      </button>
                    </div>
                  </div>
                )}
              </div>

              {errorMsg && <p className="mt-2 break-words text-[11px] text-rose-300">{errorMsg}</p>}

              <div className="mt-3 border-t border-white/[0.07] pt-2.5">
                <button
                  type="button"
                  onClick={() => {
                    setOpen(false)
                    onLock()
                  }}
                  className="flex w-full items-center gap-2 rounded-xl px-3 py-2 text-left text-xs text-rose-300 transition hover:bg-rose-500/10"
                >
                  <LogOut className="h-3.5 w-3.5" />
                  <span>{t('logout_lock')}</span>
                </button>
              </div>
            </motion.div>
          </>
        )}
      </AnimatePresence>
    </div>
  )
}
