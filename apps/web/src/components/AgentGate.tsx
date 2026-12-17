import { useEffect, useRef, useState } from 'react'
import {
  ArrowRight,
  AtSign,
  Bot,
  Check,
  Copy,
  KeyRound,
  Loader2,
  Lock,
  Mic,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
  Square,
  Wand2,
} from 'lucide-react'
import { motion, AnimatePresence } from 'motion/react'
import {
  api,
  setSessionToken,
  type AwakenAgentResponse,
  type PromptKnockResponse,
  type UserProfile,
} from '../api/client'
import { LanguageToggle, useI18n } from '../i18n/LanguageContext'
import { SpeakButton } from './SpeakButton'

interface AgentGateProps {
  onAuthenticated: (user: UserProfile, greeting?: string) => void
}

const LAST_HANDLE_KEY = 'do_agentic_last_handle'

function getStoredHandle(): string {
  try {
    return localStorage.getItem(LAST_HANDLE_KEY) || ''
  } catch {
    return ''
  }
}

function saveStoredHandle(h: string | null | undefined) {
  if (!h) return
  try {
    localStorage.setItem(LAST_HANDLE_KEY, h)
  } catch {
    // ignore
  }
}

function pickSupportedMimeType(): string {
  if (typeof MediaRecorder === 'undefined') return ''
  for (const type of ['audio/webm;codecs=opus', 'audio/webm', 'audio/mp4', 'audio/ogg;codecs=opus']) {
    if (MediaRecorder.isTypeSupported(type)) return type
  }
  return ''
}

export function AgentGate({ onAuthenticated }: AgentGateProps) {
  const { lang, setLang, t } = useI18n()
  const [tab, setTab] = useState<'knock' | 'create'>(() =>
    getStoredHandle() ? 'knock' : 'create',
  )
  const [backupMode, setBackupMode] = useState(false)

  // Knock & Challenge state
  const [handle, setHandle] = useState(() => getStoredHandle())
  const [knockResult, setKnockResult] = useState<PromptKnockResponse | null>(null)
  const [answer, setAnswer] = useState('')
  const [denialReply, setDenialReply] = useState<string | null>(null)
  const [heardText, setHeardText] = useState<string | null>(null)
  const [injectionBlocked, setInjectionBlocked] = useState(false)

  // Create AI Lock state
  const [newHandle, setNewHandle] = useState('')
  const [displayName, setDisplayName] = useState('')
  const [agentName, setAgentName] = useState('Atlas')
  const [secretPrompt, setSecretPrompt] = useState('')
  const [minted, setMinted] = useState<AwakenAgentResponse | null>(null)
  const [copied, setCopied] = useState(false)

  // Backup key fallback state
  const [backupCode, setBackupCode] = useState('')

  // Shared UI & voice state
  const [busy, setBusy] = useState(false)
  const [errorMsg, setErrorMsg] = useState<string | null>(null)
  const [voiceState, setVoiceState] = useState<'idle' | 'recording' | 'processing'>('idle')
  const [voicePurpose, setVoicePurpose] = useState<'answer' | 'create'>('answer')
  const [voiceLevel, setVoiceLevel] = useState(0)

  const mediaRef = useRef<MediaRecorder | null>(null)
  const streamRef = useRef<MediaStream | null>(null)
  const chunksRef = useRef<Blob[]>([])
  const rafRef = useRef<number | null>(null)
  const audioCtxRef = useRef<AudioContext | null>(null)

  const cleanupAudio = () => {
    if (rafRef.current) {
      cancelAnimationFrame(rafRef.current)
      rafRef.current = null
    }
    if (audioCtxRef.current) {
      void audioCtxRef.current.close().catch(() => {})
      audioCtxRef.current = null
    }
    if (streamRef.current) {
      streamRef.current.getTracks().forEach((tr) => tr.stop())
      streamRef.current = null
    }
    setVoiceLevel(0)
  }

  useEffect(() => {
    return () => {
      try {
        if (mediaRef.current && mediaRef.current.state !== 'inactive') {
          mediaRef.current.stop()
        }
      } catch {
        // ignore
      }
      cleanupAudio()
    }
  }, [])

  const submitKnock = async (overrideHandle?: string) => {
    const h = (overrideHandle ?? handle).trim()
    if (!h || busy) return
    setBusy(true)
    setErrorMsg(null)
    setDenialReply(null)
    setHeardText(null)
    setInjectionBlocked(false)
    try {
      const res = await api.promptKnock(h)
      if (res.status === 'challenge_ready') {
        setKnockResult(res)
        saveStoredHandle(res.handle)
      } else if (res.status === 'unknown_handle') {
        setKnockResult(res)
      } else {
        setKnockResult(res)
      }
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : 'Knock failed')
    } finally {
      setBusy(false)
    }
  }

  const submitTypedAnswer = async () => {
    if (!knockResult?.challenge_id || !answer.trim() || busy) return
    setBusy(true)
    setErrorMsg(null)
    setDenialReply(null)
    setHeardText(null)
    setInjectionBlocked(false)
    try {
      const res = await api.promptVerify(knockResult.challenge_id, answer.trim())
      if (res.status === 'authenticated' && res.token && res.user) {
        saveStoredHandle(res.user.handle)
        setSessionToken(res.token)
        onAuthenticated(res.user, res.agent_reply)
        return
      }
      if (res.status === 'expired') {
        setKnockResult(null)
        setErrorMsg(res.agent_reply)
        return
      }
      setDenialReply(res.agent_reply)
      setInjectionBlocked(Boolean(res.injection_detected))
      setAnswer('')
      if (res.next_challenge_id && res.next_challenge_message) {
        setKnockResult((prev) =>
          prev
            ? {
                ...prev,
                challenge_id: res.next_challenge_id,
                challenge_message: res.next_challenge_message!,
              }
            : prev,
        )
      }
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : 'Verification failed')
    } finally {
      setBusy(false)
    }
  }

  const submitCreateLock = async () => {
    const h = (newHandle || displayName).trim()
    if (!h || secretPrompt.trim().length < 8 || busy) return
    setBusy(true)
    setErrorMsg(null)
    try {
      const res = await api.promptRegister({
        handle: h,
        display_name: displayName.trim() || h,
        agent_name: agentName.trim() || 'Atlas',
        secret_prompt: secretPrompt.trim(),
      })
      saveStoredHandle(res.user.handle)
      setSessionToken(res.token)
      setMinted(res)
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : 'Could not create AI lock')
    } finally {
      setBusy(false)
    }
  }

  const submitBackupCode = async () => {
    if (!backupCode.trim() || busy) return
    setBusy(true)
    setErrorMsg(null)
    try {
      const res = await api.handshake(backupCode.trim())
      if (res.status === 'authenticated' && res.token && res.user) {
        saveStoredHandle(res.user.handle)
        setSessionToken(res.token)
        onAuthenticated(res.user, res.agent_reply)
        return
      }
      setErrorMsg(res.agent_reply)
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : 'Backup key failed')
    } finally {
      setBusy(false)
    }
  }

  const startVoice = async (purpose: 'answer' | 'create') => {
    if (busy || voiceState !== 'idle') return
    if (purpose === 'answer' && !knockResult?.challenge_id) return
    if (!navigator.mediaDevices?.getUserMedia) {
      setErrorMsg(t('voice_mic_error'))
      return
    }
    setVoicePurpose(purpose)
    setErrorMsg(null)
    setDenialReply(null)
    setHeardText(null)
    setInjectionBlocked(false)
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true })
      streamRef.current = stream
      chunksRef.current = []

      try {
        const AudioCtx =
          window.AudioContext ||
          (window as unknown as { webkitAudioContext: typeof AudioContext }).webkitAudioContext
        const ctx = new AudioCtx()
        audioCtxRef.current = ctx
        const src = ctx.createMediaStreamSource(stream)
        const analyser = ctx.createAnalyser()
        analyser.fftSize = 256
        src.connect(analyser)
        const data = new Uint8Array(analyser.frequencyBinCount)
        const tick = () => {
          analyser.getByteFrequencyData(data)
          let sum = 0
          for (let i = 0; i < data.length; i++) sum += data[i]
          setVoiceLevel(Math.min(1, (sum / data.length / 255) * 2.4))
          rafRef.current = requestAnimationFrame(tick)
        }
        tick()
      } catch {
        // visualizer optional
      }

      const mimeType = pickSupportedMimeType()
      const recorder = mimeType ? new MediaRecorder(stream, { mimeType }) : new MediaRecorder(stream)
      mediaRef.current = recorder

      recorder.ondataavailable = (ev) => {
        if (ev.data && ev.data.size > 0) chunksRef.current.push(ev.data)
      }

      recorder.onstop = async () => {
        const type = recorder.mimeType || mimeType || 'audio/webm'
        const blob = new Blob(chunksRef.current, { type })
        cleanupAudio()
        if (blob.size < 350) {
          setVoiceState('idle')
          return
        }
        setVoiceState('processing')
        try {
          if (purpose === 'create') {
            const res = await api.promptVoiceRegister(blob)
            if (res.detected_language === 'ka' && lang !== 'ka') setLang('ka')
            saveStoredHandle(res.user.handle)
            setSessionToken(res.token)
            setMinted(res)
          } else if (knockResult?.challenge_id) {
            const res = await api.promptVerifyVoice(knockResult.challenge_id, blob)
            if (res.transcript) setHeardText(res.transcript)
            if (res.status === 'authenticated' && res.token && res.user) {
              saveStoredHandle(res.user.handle)
              setSessionToken(res.token)
              onAuthenticated(res.user, res.agent_reply)
              return
            }
            if (res.status === 'expired') {
              setKnockResult(null)
              setErrorMsg(res.agent_reply)
              return
            }
            setDenialReply(res.agent_reply)
            setInjectionBlocked(Boolean(res.injection_detected))
            if (res.next_challenge_id && res.next_challenge_message) {
              setKnockResult((prev) =>
                prev
                  ? {
                      ...prev,
                      challenge_id: res.next_challenge_id,
                      challenge_message: res.next_challenge_message!,
                    }
                  : prev,
              )
            }
          }
        } catch (err) {
          setErrorMsg(err instanceof Error ? err.message : t('voice_mic_error'))
        } finally {
          setVoiceState('idle')
        }
      }

      recorder.start()
      setVoiceState('recording')
    } catch {
      cleanupAudio()
      setVoiceState('idle')
      setErrorMsg(t('voice_mic_error'))
    }
  }

  const toggleVoice = (purpose: 'answer' | 'create') => {
    if (voiceState === 'idle') {
      void startVoice(purpose)
    } else if (voiceState === 'recording' && voicePurpose === purpose) {
      mediaRef.current?.stop()
    }
  }

  const copyBackup = async (code: string) => {
    try {
      await navigator.clipboard.writeText(code)
      setCopied(true)
      setTimeout(() => setCopied(false), 1600)
    } catch {
      // ignore
    }
  }

  const templates = [
    { label: t('lp_tpl_1_label'), text: t('lp_tpl_1_text') },
    { label: t('lp_tpl_2_label'), text: t('lp_tpl_2_text') },
    { label: t('lp_tpl_3_label'), text: t('lp_tpl_3_text') },
  ]
  const bars = [0.55, 1.0, 0.78, 0.48, 0.85]

  return (
    <div className="relative flex min-h-dvh w-full max-w-full flex-col items-center justify-center overflow-x-clip px-4 pt-16 pb-12">
      {/* Top-right Language Switcher */}
      <div className="fixed top-[max(1rem,env(safe-area-inset-top))] right-4 z-20 sm:top-5 sm:right-5">
        <LanguageToggle />
      </div>

      <div className="w-full max-w-xl">
        {/* Hero */}
        <div className="flex flex-col items-center text-center">
          <div className="relative flex h-14 w-14 items-center justify-center">
            <span className="agent-pulse-ring absolute inset-0 rounded-full bg-amber-300/25" />
            <div className="relative flex h-12 w-12 items-center justify-center rounded-full border border-amber-300/35 bg-gradient-to-br from-amber-300/20 via-[#151821] to-emerald-400/20 shadow-[0_0_40px_rgba(245,185,82,0.2)]">
              <Sparkles className="h-5 w-5 text-amber-200" />
            </div>
          </div>

          <span
            className="mt-4 text-2xl tracking-tight text-[#F4F2EC]/80"
            style={{ fontFamily: 'var(--font-serif)' }}
          >
            do<span className="text-amber-300">.</span>
          </span>

          <h1
            className="mt-2 text-3xl sm:text-5xl leading-tight text-[#F4F2EC]"
            style={{ fontFamily: 'var(--font-serif)' }}
          >
            {minted
              ? t('gate_title_awake')
              : tab === 'create'
                ? t('lp_title_create')
                : t('lp_title_knock')}
          </h1>

          <p className="mt-2 max-w-md text-xs sm:text-sm leading-relaxed text-zinc-400">
            {minted
              ? minted.agent_reply
              : tab === 'create'
                ? t('lp_subtitle_create')
                : t('lp_subtitle_knock')}
          </p>
        </div>

        <AnimatePresence mode="wait">
          {minted ? (
            <motion.div
              key="minted"
              initial={{ opacity: 0, y: 16, scale: 0.98 }}
              animate={{ opacity: 1, y: 0, scale: 1 }}
              exit={{ opacity: 0, y: -12 }}
              className="mt-7 overflow-hidden rounded-2xl border border-emerald-400/30 bg-[#12151C] shadow-[0_24px_70px_-30px_rgba(0,0,0,0.95)]"
            >
              <div className="h-[2px] w-full bg-gradient-to-r from-emerald-400 via-amber-300/70 to-transparent" />
              <div className="p-5 sm:p-6 text-center">
                <div className="inline-flex items-center gap-1.5 rounded-full border border-emerald-400/30 bg-emerald-400/12 px-3 py-1 text-[11px] font-medium text-emerald-200">
                  <ShieldCheck className="h-3.5 w-3.5" />
                  <span>{t('lp_encrypted_badge')}</span>
                </div>

                {minted.user.handle && (
                  <p className="mt-3 font-mono text-lg text-[#F4F2EC]">
                    @{minted.user.handle} <span className="text-zinc-500">·</span>{' '}
                    <span className="text-amber-200">{minted.user.agent_name}</span>
                  </p>
                )}

                {minted.saved_secret_prompt && (
                  <div className="mt-4 rounded-xl border border-amber-300/20 bg-amber-300/[0.05] p-3.5 text-left">
                    <p className="font-mono text-[10px] uppercase tracking-wider text-amber-200/80">
                      {t('lp_rule_label')}
                    </p>
                    <p className="mt-1 break-words text-xs leading-relaxed text-[#F4F2EC]">
                      “{minted.saved_secret_prompt}”
                    </p>
                  </div>
                )}

                <p className="mt-4 text-[11px] text-zinc-400">{t('lp_backup_note')}</p>
                <div className="mt-2 flex items-center justify-center gap-2 rounded-xl border border-white/10 bg-[#0B0C0F] px-4 py-3">
                  <KeyRound className="h-3.5 w-3.5 shrink-0 text-amber-300" />
                  <code className="min-w-0 break-all font-mono text-sm tracking-wide text-amber-200 select-all">
                    {minted.agent_code}
                  </code>
                  <button
                    type="button"
                    onClick={() => void copyBackup(minted.agent_code)}
                    className="shrink-0 rounded-md p-1 text-zinc-400 hover:bg-white/10 hover:text-white"
                  >
                    {copied ? (
                      <Check className="h-3.5 w-3.5 text-emerald-400" />
                    ) : (
                      <Copy className="h-3.5 w-3.5" />
                    )}
                  </button>
                </div>

                <div className="mt-6 flex justify-center">
                  <button
                    type="button"
                    onClick={() => onAuthenticated(minted.user, minted.agent_reply)}
                    className="inline-flex w-full items-center justify-center gap-1.5 rounded-xl bg-amber-300 px-5 py-3 text-xs font-semibold text-[#0B0C0F] transition hover:bg-amber-200 sm:w-auto"
                  >
                    <span>{t('gate_enter_stage')}</span>
                    <ArrowRight className="h-3.5 w-3.5" />
                  </button>
                </div>
              </div>
            </motion.div>
          ) : (
            <motion.div
              key="main-gate"
              initial={{ opacity: 0, y: 12 }}
              animate={{ opacity: 1, y: 0 }}
              exit={{ opacity: 0, y: -12 }}
              className="mt-7 space-y-4"
            >
              {/* Clean 2-Tab Switcher: Unlock vs Create AI Lock */}
              {!backupMode && (
                <div className="mx-auto grid max-w-xs grid-cols-2 rounded-full border border-white/[0.09] bg-[#101218] p-1">
                  <button
                    type="button"
                    onClick={() => {
                      setTab('knock')
                      setErrorMsg(null)
                    }}
                    className={`flex items-center justify-center gap-1.5 rounded-full py-2 text-xs font-semibold transition ${
                      tab === 'knock'
                        ? 'bg-[#F4F2EC] text-[#0B0C0F]'
                        : 'text-zinc-400 hover:text-zinc-200'
                    }`}
                  >
                    <Lock className="h-3.5 w-3.5" />
                    <span>{t('lp_tab_knock')}</span>
                  </button>
                  <button
                    type="button"
                    onClick={() => {
                      setTab('create')
                      setErrorMsg(null)
                    }}
                    className={`flex items-center justify-center gap-1.5 rounded-full py-2 text-xs font-semibold transition ${
                      tab === 'create'
                        ? 'bg-amber-300 text-[#0B0C0F]'
                        : 'text-zinc-400 hover:text-zinc-200'
                    }`}
                  >
                    <Wand2 className="h-3.5 w-3.5" />
                    <span>{t('lp_tab_create')}</span>
                  </button>
                </div>
              )}

              {backupMode ? (
                <div className="rounded-2xl border border-white/[0.1] bg-[#13151B]/95 p-4 space-y-3">
                  <p className="font-mono text-[10px] uppercase tracking-widest text-zinc-400">
                    {t('lp_backup_toggle')}
                  </p>
                  <div className="flex min-w-0 items-center gap-2">
                    <input
                      type="text"
                      value={backupCode}
                      onChange={(e) => setBackupCode(e.target.value)}
                      onKeyDown={(e) => {
                        if (e.key === 'Enter') void submitBackupCode()
                      }}
                      placeholder={t('gate_placeholder')}
                      className="min-w-0 flex-1 rounded-xl border border-white/10 bg-[#0B0C0F] px-3 py-2.5 text-sm text-[#F4F2EC] placeholder:text-zinc-500 focus:border-amber-300/45 focus:outline-none"
                    />
                    <button
                      type="button"
                      disabled={!backupCode.trim() || busy}
                      onClick={() => void submitBackupCode()}
                      className="inline-flex h-10 shrink-0 items-center gap-1.5 rounded-xl bg-amber-300 px-4 text-xs font-semibold text-[#0B0C0F] transition hover:bg-amber-200 disabled:opacity-40"
                    >
                      {busy ? <Loader2 className="h-4 w-4 animate-spin" /> : <span>{t('gate_unlock')}</span>}
                    </button>
                  </div>
                </div>
              ) : tab === 'knock' ? (
                /* ---------- KNOCK & LIVING SECRET PROMPT CHALLENGE ---------- */
                <div className="space-y-4">
                  {knockResult?.status !== 'challenge_ready' ? (
                    <div className="rounded-2xl border border-white/[0.1] bg-[#13151B]/95 p-4 shadow-[0_24px_60px_-30px_rgba(0,0,0,0.95)]">
                      <label className="font-mono text-[10px] uppercase tracking-widest text-zinc-400">
                        {t('lp_handle_label')}
                      </label>
                      <div className="mt-2 flex min-w-0 items-center gap-2">
                        <div className="flex min-w-0 flex-1 items-center gap-1.5 rounded-xl border border-white/10 bg-[#0B0C0F] px-3 py-2.5 focus-within:border-amber-300/45">
                          <AtSign className="h-4 w-4 shrink-0 text-amber-300/80" />
                          <input
                            type="text"
                            value={handle}
                            onChange={(e) => setHandle(e.target.value)}
                            onKeyDown={(e) => {
                              if (e.key === 'Enter') void submitKnock()
                            }}
                            placeholder={t('lp_handle_ph')}
                            className="min-w-0 flex-1 bg-transparent text-sm sm:text-base text-[#F4F2EC] placeholder:text-zinc-600 focus:outline-none"
                          />
                        </div>
                        <button
                          type="button"
                          disabled={!handle.trim() || busy}
                          onClick={() => void submitKnock()}
                          className="inline-flex h-11 shrink-0 items-center gap-1.5 rounded-xl bg-amber-300 px-4 text-xs font-semibold text-[#0B0C0F] transition hover:bg-amber-200 disabled:opacity-40"
                        >
                          {busy ? (
                            <Loader2 className="h-4 w-4 animate-spin" />
                          ) : (
                            <>
                              <span>{t('lp_knock_btn')}</span>
                              <ArrowRight className="h-3.5 w-3.5" />
                            </>
                          )}
                        </button>
                      </div>

                      {knockResult && knockResult.status === 'unknown_handle' && (
                        <div className="mt-3.5 rounded-xl border border-amber-300/25 bg-amber-300/[0.06] p-3.5">
                          <p className="break-words text-xs leading-relaxed text-amber-100">
                            {knockResult.agent_reply}
                          </p>
                          <button
                            type="button"
                            onClick={() => {
                              setNewHandle(knockResult.handle)
                              setDisplayName(knockResult.handle)
                              setTab('create')
                              setKnockResult(null)
                            }}
                            className="mt-3 inline-flex items-center gap-1.5 rounded-lg bg-amber-300 px-3 py-1.5 text-xs font-semibold text-[#0B0C0F] hover:bg-amber-200"
                          >
                            <Wand2 className="h-3.5 w-3.5" />
                            <span>
                              {t('lp_create_btn')} (@{knockResult.handle})
                            </span>
                          </button>
                        </div>
                      )}
                    </div>
                  ) : (
                    /* ---------- AGENT LIVE AT THE DOOR! ---------- */
                    <motion.div
                      initial={{ opacity: 0, y: 10 }}
                      animate={{ opacity: 1, y: 0 }}
                      className="overflow-hidden rounded-2xl border border-amber-300/30 bg-[#12151C] shadow-[0_24px_60px_-30px_rgba(0,0,0,0.95)]"
                    >
                      <div className="h-[2px] w-full bg-gradient-to-r from-amber-300 via-emerald-400/70 to-transparent" />
                      <div className="p-4 sm:p-5 space-y-4">
                        <div className="flex items-center justify-between gap-2">
                          <div className="flex items-center gap-2">
                            <span className="inline-flex items-center gap-1.5 rounded-full border border-emerald-400/30 bg-emerald-400/12 px-2.5 py-0.5 text-[11px] font-medium text-emerald-200">
                              <Bot className="h-3 w-3" />
                              {knockResult.agent_name} · @{knockResult.handle}
                            </span>
                          </div>
                          <button
                            type="button"
                            onClick={() => {
                              setKnockResult(null)
                              setDenialReply(null)
                              setHeardText(null)
                              setAnswer('')
                            }}
                            className="text-[11px] text-zinc-500 hover:text-zinc-200"
                          >
                            {t('lp_change_handle')}
                          </button>
                        </div>

                        {/* Agent's Live Custom Challenge Speech Bubble */}
                        <div className="flex items-start justify-between gap-3 rounded-xl border border-white/[0.08] bg-[#0B0C0F] p-4">
                          <p className="min-w-0 flex-1 break-words text-sm sm:text-base leading-relaxed text-[#F4F2EC]">
                            “{knockResult.challenge_message}”
                          </p>
                          <SpeakButton
                            text={knockResult.challenge_message}
                            isPublicGate
                            compact
                          />
                        </div>

                        {/* Speak Answer Button (works in selected Georgian / English!) */}
                        <button
                          type="button"
                          disabled={busy || voiceState === 'processing'}
                          onClick={() => toggleVoice('answer')}
                          className={`flex w-full items-center justify-center gap-2.5 rounded-xl border px-4 py-3 text-xs sm:text-sm font-semibold transition active:scale-[0.99] disabled:opacity-60 ${
                            voiceState === 'recording' && voicePurpose === 'answer'
                              ? 'border-emerald-400/70 bg-emerald-400/18 text-emerald-100 shadow-[0_0_28px_-6px_rgba(63,210,155,0.5)]'
                              : voiceState === 'processing' && voicePurpose === 'answer'
                                ? 'border-amber-300/50 bg-amber-300/15 text-amber-100'
                                : 'border-amber-300/35 bg-amber-300/12 text-amber-100 hover:bg-amber-300/20'
                          }`}
                        >
                          {voiceState === 'processing' && voicePurpose === 'answer' ? (
                            <>
                              <Loader2 className="h-4 w-4 animate-spin text-amber-300" />
                              <span>{t('lp_judging')}</span>
                            </>
                          ) : voiceState === 'recording' && voicePurpose === 'answer' ? (
                            <>
                              <Square className="h-3.5 w-3.5 fill-current text-emerald-300" />
                              <span className="flex h-4 items-center gap-0.5">
                                {bars.map((mult, idx) => (
                                  <span
                                    key={idx}
                                    style={{
                                      height: `${Math.max(22, Math.round((0.22 + voiceLevel * mult) * 100))}%`,
                                    }}
                                    className="w-0.5 rounded-full bg-emerald-300 transition-all duration-75"
                                  />
                                ))}
                              </span>
                              <span>{t('lp_listening_answer')}</span>
                            </>
                          ) : (
                            <>
                              <Mic className="h-4 w-4 text-amber-300" />
                              <span>{t('lp_speak_answer')}</span>
                            </>
                          )}
                        </button>

                        {/* Or Type Answer */}
                        <div className="flex min-w-0 items-center gap-2">
                          <input
                            type="text"
                            value={answer}
                            onChange={(e) => setAnswer(e.target.value)}
                            onKeyDown={(e) => {
                              if (e.key === 'Enter') void submitTypedAnswer()
                            }}
                            placeholder={t('lp_answer_ph')}
                            autoFocus
                            className="min-w-0 flex-1 rounded-xl border border-white/10 bg-[#0B0C0F] px-3.5 py-2.5 text-sm text-[#F4F2EC] placeholder:text-zinc-500 focus:border-amber-300/45 focus:outline-none"
                          />
                          <button
                            type="button"
                            disabled={!answer.trim() || busy || voiceState !== 'idle'}
                            onClick={() => void submitTypedAnswer()}
                            className="inline-flex h-10 shrink-0 items-center gap-1.5 rounded-xl bg-amber-300 px-4 text-xs font-semibold text-[#0B0C0F] transition hover:bg-amber-200 disabled:opacity-40"
                          >
                            {busy ? (
                              <Loader2 className="h-4 w-4 animate-spin" />
                            ) : (
                              <>
                                <span>{t('gate_unlock')}</span>
                                <ArrowRight className="h-3.5 w-3.5" />
                              </>
                            )}
                          </button>
                        </div>

                        {/* Denial / Injection Feedback */}
                        <AnimatePresence>
                          {denialReply && (
                            <motion.div
                              initial={{ opacity: 0, y: 6 }}
                              animate={{ opacity: 1, y: 0 }}
                              exit={{ opacity: 0 }}
                              className="rounded-xl border border-rose-400/30 bg-rose-500/[0.08] p-3.5"
                            >
                              {injectionBlocked && (
                                <span className="mb-1.5 inline-flex items-center gap-1 rounded-full bg-rose-500/20 px-2 py-0.5 font-mono text-[10px] font-semibold uppercase text-rose-200">
                                  <ShieldAlert className="h-3 w-3" />
                                  {t('lp_injection_badge')}
                                </span>
                              )}
                              {heardText && (
                                <p className="mb-1 break-words font-mono text-[11px] text-zinc-400">
                                  {t('voice_login_heard')} “{heardText}”
                                </p>
                              )}
                              <p className="break-words text-xs leading-relaxed text-rose-100">
                                {denialReply}
                              </p>
                            </motion.div>
                          )}
                        </AnimatePresence>
                      </div>
                    </motion.div>
                  )}
                </div>
              ) : (
                /* ---------- CREATE YOUR OWN LIVING SECRET PROMPT ---------- */
                <div className="rounded-2xl border border-white/[0.09] bg-[#12151C] p-4 sm:p-5 space-y-4 shadow-[0_24px_60px_-30px_rgba(0,0,0,0.95)]">
                  {/* Zero-Typing Voice Creation */}
                  <div className="rounded-xl border border-emerald-400/25 bg-emerald-400/[0.05] p-3.5">
                    <button
                      type="button"
                      disabled={busy || voiceState === 'processing'}
                      onClick={() => toggleVoice('create')}
                      className={`flex w-full items-center justify-center gap-2.5 rounded-xl border px-3.5 py-3 text-xs font-semibold transition active:scale-[0.99] disabled:opacity-50 ${
                        voiceState === 'recording' && voicePurpose === 'create'
                          ? 'border-emerald-300 bg-emerald-400/25 text-emerald-50'
                          : voiceState === 'processing' && voicePurpose === 'create'
                            ? 'border-amber-300/45 bg-amber-300/15 text-amber-100'
                            : 'border-emerald-400/45 bg-emerald-400/15 text-emerald-100 hover:bg-emerald-400/25'
                      }`}
                    >
                      {voiceState === 'processing' && voicePurpose === 'create' ? (
                        <>
                          <Loader2 className="h-4 w-4 animate-spin text-amber-300" />
                          <span>{t('lp_voice_create_building')}</span>
                        </>
                      ) : voiceState === 'recording' && voicePurpose === 'create' ? (
                        <>
                          <Square className="h-3.5 w-3.5 fill-current text-emerald-200" />
                          <span className="flex h-4 items-center gap-0.5">
                            {bars.map((mult, idx) => (
                              <span
                                key={idx}
                                style={{
                                  height: `${Math.max(22, Math.round((0.22 + voiceLevel * mult) * 100))}%`,
                                }}
                                className="w-0.5 rounded-full bg-emerald-200 transition-all duration-75"
                              />
                            ))}
                          </span>
                          <span className="truncate">{t('lp_voice_create_listening')}</span>
                        </>
                      ) : (
                        <>
                          <Mic className="h-4 w-4 shrink-0 text-emerald-300" />
                          <span className="truncate">{t('lp_voice_create_btn')}</span>
                        </>
                      )}
                    </button>
                    <p className="mt-2 break-words text-center text-[11px] text-zinc-400">
                      {t('lp_voice_create_hint')}
                    </p>
                  </div>

                  <div className="flex items-center gap-2 text-[10px] uppercase tracking-widest text-zinc-600">
                    <span className="h-[1px] flex-1 bg-white/[0.07]" />
                    <span>{t('voice_awaken_or_type')}</span>
                    <span className="h-[1px] flex-1 bg-white/[0.07]" />
                  </div>

                  <div className="grid gap-3 sm:grid-cols-3">
                    <div>
                      <label className="text-[11px] text-zinc-400">{t('lp_handle_label')}</label>
                      <input
                        type="text"
                        value={newHandle}
                        onChange={(e) => setNewHandle(e.target.value)}
                        placeholder={t('lp_handle_ph')}
                        className="mt-1 w-full rounded-xl border border-white/10 bg-[#0B0C0F] px-3 py-2 text-xs text-[#F4F2EC] placeholder:text-zinc-600 focus:border-amber-300/45 focus:outline-none"
                      />
                    </div>
                    <div>
                      <label className="text-[11px] text-zinc-400">{t('gate_call_you')}</label>
                      <input
                        type="text"
                        value={displayName}
                        onChange={(e) => setDisplayName(e.target.value)}
                        placeholder={t('gate_call_you_ph')}
                        className="mt-1 w-full rounded-xl border border-white/10 bg-[#0B0C0F] px-3 py-2 text-xs text-[#F4F2EC] placeholder:text-zinc-600 focus:border-amber-300/45 focus:outline-none"
                      />
                    </div>
                    <div>
                      <label className="text-[11px] text-zinc-400">{t('gate_agent_name')}</label>
                      <input
                        type="text"
                        value={agentName}
                        onChange={(e) => setAgentName(e.target.value)}
                        placeholder="Atlas"
                        className="mt-1 w-full rounded-xl border border-white/10 bg-[#0B0C0F] px-3 py-2 text-xs text-[#F4F2EC] placeholder:text-zinc-600 focus:border-amber-300/45 focus:outline-none"
                      />
                    </div>
                  </div>

                  <div>
                    <label className="text-[11px] text-zinc-400">{t('lp_rule_label')}</label>
                    <textarea
                      value={secretPrompt}
                      onChange={(e) => setSecretPrompt(e.target.value)}
                      rows={3}
                      placeholder={t('lp_rule_ph')}
                      className="mt-1 w-full resize-none rounded-xl border border-white/10 bg-[#0B0C0F] px-3 py-2.5 text-xs sm:text-sm leading-relaxed text-[#F4F2EC] placeholder:text-zinc-600 focus:border-amber-300/45 focus:outline-none"
                    />

                    {/* 1-Tap Creative Lock Ideas */}
                    <div className="mt-2.5 flex flex-wrap items-center gap-1.5">
                      <span className="text-[10px] text-zinc-500">{t('lp_templates_label')}</span>
                      {templates.map((tpl) => (
                        <button
                          key={tpl.label}
                          type="button"
                          onClick={() => setSecretPrompt(tpl.text)}
                          className="rounded-full border border-white/[0.09] bg-white/[0.03] px-2.5 py-1 text-[11px] text-zinc-300 transition hover:border-amber-300/45 hover:bg-amber-300/10 hover:text-amber-100"
                        >
                          {tpl.label}
                        </button>
                      ))}
                    </div>
                  </div>

                  <button
                    type="button"
                    disabled={!(newHandle || displayName).trim() || secretPrompt.trim().length < 8 || busy}
                    onClick={() => void submitCreateLock()}
                    className="inline-flex w-full items-center justify-center gap-2 rounded-xl bg-amber-300 px-4 py-3 text-xs font-semibold text-[#0B0C0F] transition hover:bg-amber-200 disabled:opacity-40"
                  >
                    {busy ? (
                      <Loader2 className="h-4 w-4 animate-spin" />
                    ) : (
                      <Wand2 className="h-4 w-4" />
                    )}
                    <span>{t('lp_create_btn')}</span>
                  </button>
                </div>
              )}

              {errorMsg && (
                <p className="break-words text-center text-xs text-rose-300">{errorMsg}</p>
              )}

              {/* Quiet Backup PQ Key Toggle + Public AI Lock Viral Game */}
              <div className="space-y-2 pt-1 text-center">
                <button
                  type="button"
                  onClick={() => {
                    setBackupMode((v) => !v)
                    setErrorMsg(null)
                  }}
                  className="text-[11px] text-zinc-500 transition hover:text-zinc-300"
                >
                  {backupMode ? t('lp_backup_back') : t('lp_backup_toggle')}
                </button>
                <div>
                  <a
                    href="/lock/new"
                    className="inline-flex items-center gap-1 text-[11px] text-emerald-300/80 transition hover:text-emerald-200 hover:underline"
                  >
                    <Sparkles className="h-3 w-3" />
                    <span>{t('viral_lock_try_gate')}</span>
                  </a>
                </div>
              </div>
            </motion.div>
          )}
        </AnimatePresence>
      </div>
    </div>
  )
}
