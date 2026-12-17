import { useRef, useState } from 'react'
import {
  AudioLines,
  Check,
  Copy,
  KeyRound,
  Loader2,
  LogOut,
  Mic,
  RefreshCw,
  ShieldCheck,
  Sparkles,
  Square,
  Trash2,
} from 'lucide-react'
import { motion, AnimatePresence } from 'motion/react'
import { api, type UserProfile } from '../api/client'
import { useI18n } from '../i18n/LanguageContext'

interface AgentIdentityMenuProps {
  user: UserProfile
  onLock: () => void
}

function pickSupportedMimeType(): string {
  if (typeof MediaRecorder === 'undefined') return ''
  for (const type of ['audio/webm;codecs=opus', 'audio/webm', 'audio/mp4', 'audio/ogg;codecs=opus']) {
    if (MediaRecorder.isTypeSupported(type)) return type
  }
  return ''
}

export function AgentIdentityMenu({ user, onLock }: AgentIdentityMenuProps) {
  const { t } = useI18n()
  const [open, setOpen] = useState(false)
  const [customCode, setCustomCode] = useState('')
  const [updating, setUpdating] = useState(false)
  const [savedCode, setSavedCode] = useState<string | null>(null)
  const [errorMsg, setErrorMsg] = useState<string | null>(null)
  const [copied, setCopied] = useState(false)

  const [voiceEnrolled, setVoiceEnrolled] = useState(Boolean(user.voice_enrolled))
  const [voiceSamples, setVoiceSamples] = useState(user.voice_samples || 0)
  const [vpState, setVpState] = useState<'idle' | 'recording' | 'saving'>('idle')
  const [vpReply, setVpReply] = useState<string | null>(null)
  const mediaRef = useRef<MediaRecorder | null>(null)
  const streamRef = useRef<MediaStream | null>(null)
  const chunksRef = useRef<Blob[]>([])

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

  const toggleEnrollVoice = async () => {
    if (vpState === 'recording') {
      mediaRef.current?.stop()
      return
    }
    if (vpState !== 'idle') return
    setErrorMsg(null)
    setVpReply(null)
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true })
      streamRef.current = stream
      chunksRef.current = []
      const mimeType = pickSupportedMimeType()
      const recorder = mimeType ? new MediaRecorder(stream, { mimeType }) : new MediaRecorder(stream)
      mediaRef.current = recorder

      recorder.ondataavailable = (ev) => {
        if (ev.data && ev.data.size > 0) chunksRef.current.push(ev.data)
      }
      recorder.onstop = async () => {
        const type = recorder.mimeType || mimeType || 'audio/webm'
        const blob = new Blob(chunksRef.current, { type })
        streamRef.current?.getTracks().forEach((tr) => tr.stop())
        streamRef.current = null
        if (blob.size < 400) {
          setVpState('idle')
          return
        }
        setVpState('saving')
        try {
          const res = await api.enrollVoiceprint(blob)
          setVoiceEnrolled(res.voice_enrolled)
          setVoiceSamples(res.voice_samples)
          setVpReply(res.agent_reply)
        } catch (err) {
          setErrorMsg(err instanceof Error ? err.message : t('voice_mic_error'))
        } finally {
          setVpState('idle')
        }
      }
      recorder.start()
      setVpState('recording')
    } catch {
      setErrorMsg(t('voice_mic_error'))
      setVpState('idle')
    }
  }

  const clearVoiceprint = async () => {
    setErrorMsg(null)
    setVpReply(null)
    try {
      const res = await api.clearVoiceprint()
      setVoiceEnrolled(res.voice_enrolled)
      setVoiceSamples(res.voice_samples)
      setVpReply(res.agent_reply)
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : 'Failed to reset voiceprint')
    }
  }

  return (
    <div className="relative">
      <button
        type="button"
        onClick={() => {
          setOpen((v) => !v)
          setErrorMsg(null)
        }}
        className="inline-flex items-center gap-1.5 rounded-full border border-white/[0.1] bg-[#13151B] px-3 py-1.5 text-xs font-medium text-[#F4F2EC] transition hover:border-amber-300/35"
      >
        <Sparkles className="h-3 w-3 text-amber-300" />
        <span className="max-w-[90px] truncate">{user.agent_name}</span>
        <span className="hidden text-zinc-600 sm:inline">·</span>
        <span className="hidden max-w-[90px] truncate text-zinc-300 sm:inline">
          {user.display_name}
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
              className="fixed top-[max(4.25rem,calc(env(safe-area-inset-top)+3.75rem))] right-3.5 left-3.5 z-50 max-h-[80dvh] overflow-y-auto rounded-2xl border border-white/10 bg-[#141720] p-4 shadow-2xl sm:absolute sm:top-auto sm:right-0 sm:left-auto sm:mt-2 sm:w-80"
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
                <strong className="text-amber-200">{user.display_name}</strong>{' '}
                {t('isolated_memory')}
              </p>

              {/* Secret Agent Code Update */}
              <div className="mt-3.5 rounded-xl border border-white/[0.08] bg-[#0D0F15] p-3">
                <p className="flex items-center gap-1.5 font-mono text-[10px] uppercase tracking-wider text-zinc-400">
                  <KeyRound className="h-3 w-3 text-amber-300" />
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
                    className="shrink-0 rounded-lg bg-amber-300 px-2.5 py-1.5 text-[11px] font-semibold text-[#0B0C0F] transition hover:bg-amber-200 disabled:opacity-40"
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

              {/* Voiceprint Biometrics Section */}
              <div className="mt-3 rounded-xl border border-white/[0.08] bg-[#0D0F15] p-3">
                <div className="flex items-center justify-between gap-2">
                  <p className="flex items-center gap-1.5 font-mono text-[10px] uppercase tracking-wider text-zinc-400">
                    <AudioLines className="h-3 w-3 text-emerald-300" />
                    {t('voiceprint_section')}
                  </p>
                  {voiceEnrolled && (
                    <span className="rounded-full bg-emerald-400/12 px-2 py-0.5 font-mono text-[9px] text-emerald-300">
                      {t('voiceprint_enrolled')} · {voiceSamples}/5
                    </span>
                  )}
                </div>

                {!voiceEnrolled && (
                  <p className="mt-1 text-[11px] text-zinc-500">{t('voiceprint_not_set')}</p>
                )}

                <div className="mt-2 flex items-center gap-1.5">
                  <button
                    type="button"
                    disabled={vpState === 'saving'}
                    onClick={() => void toggleEnrollVoice()}
                    className={`flex flex-1 items-center justify-center gap-1.5 rounded-lg border px-2.5 py-1.5 text-[11px] font-medium transition ${
                      vpState === 'recording'
                        ? 'border-emerald-400/60 bg-emerald-400/18 text-emerald-100'
                        : 'border-white/[0.08] bg-white/[0.03] text-zinc-200 hover:border-emerald-400/35 hover:text-emerald-200'
                    }`}
                  >
                    {vpState === 'saving' ? (
                      <Loader2 className="h-3 w-3 animate-spin" />
                    ) : vpState === 'recording' ? (
                      <Square className="h-2.5 w-2.5 fill-current text-emerald-300" />
                    ) : (
                      <Mic className="h-3 w-3 text-emerald-300" />
                    )}
                    <span>
                      {vpState === 'saving'
                        ? t('voiceprint_saving')
                        : vpState === 'recording'
                          ? t('voiceprint_recording')
                          : t('voiceprint_record_btn')}
                    </span>
                  </button>

                  {voiceEnrolled && (
                    <button
                      type="button"
                      onClick={() => void clearVoiceprint()}
                      title={t('voiceprint_reset')}
                      className="rounded-lg border border-white/[0.08] p-1.5 text-zinc-400 transition hover:border-rose-400/30 hover:text-rose-300"
                    >
                      <Trash2 className="h-3.5 w-3.5" />
                    </button>
                  )}
                </div>

                {vpReply && <p className="mt-2 break-words text-[11px] text-emerald-200">{vpReply}</p>}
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
