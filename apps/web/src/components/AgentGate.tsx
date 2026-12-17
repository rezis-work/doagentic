import { useEffect, useRef, useState } from 'react'
import {
  ArrowRight,
  AudioLines,
  Check,
  Copy,
  KeyRound,
  Loader2,
  Mic,
  ShieldAlert,
  Sparkles,
  Square,
} from 'lucide-react'
import { motion, AnimatePresence } from 'motion/react'
import {
  api,
  setSessionToken,
  type AwakenAgentResponse,
  type HandshakeResponse,
  type UserProfile,
  type VoiceHandshakeResponse,
} from '../api/client'
import { LanguageToggle, useI18n } from '../i18n/LanguageContext'

interface AgentGateProps {
  onAuthenticated: (user: UserProfile, greeting?: string) => void
}

function pickSupportedMimeType(): string {
  if (typeof MediaRecorder === 'undefined') return ''
  const candidates = [
    'audio/webm;codecs=opus',
    'audio/webm',
    'audio/mp4',
    'audio/ogg;codecs=opus',
  ]
  for (const type of candidates) {
    if (MediaRecorder.isTypeSupported(type)) return type
  }
  return ''
}

export function AgentGate({ onAuthenticated }: AgentGateProps) {
  const { lang, setLang, t } = useI18n()
  const [message, setMessage] = useState('')
  const [busy, setBusy] = useState(false)
  const [voiceState, setVoiceState] = useState<'idle' | 'recording' | 'verifying'>('idle')
  const [voicePurpose, setVoicePurpose] = useState<'login' | 'awaken'>('login')
  const [voiceLevel, setVoiceLevel] = useState(0)
  const [errorMsg, setErrorMsg] = useState<string | null>(null)
  const [unknownReply, setUnknownReply] = useState<HandshakeResponse | null>(null)
  const [voiceFeedback, setVoiceFeedback] = useState<VoiceHandshakeResponse | null>(null)

  const [awakenOpen, setAwakenOpen] = useState(false)
  const [displayName, setDisplayName] = useState('')
  const [agentName, setAgentName] = useState('Atlas')
  const [customCode, setCustomCode] = useState('')
  const [minted, setMinted] = useState<AwakenAgentResponse | null>(null)
  const [copied, setCopied] = useState(false)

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

  const submitHandshake = async (raw?: string) => {
    const text = (raw ?? message).trim()
    if (!text || busy) return
    setBusy(true)
    setErrorMsg(null)
    setUnknownReply(null)
    setVoiceFeedback(null)
    try {
      const res = await api.handshake(text)
      if (res.status === 'authenticated' && res.token && res.user) {
        setSessionToken(res.token)
        onAuthenticated(res.user, res.agent_reply)
        return
      }
      setUnknownReply(res)
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : 'Handshake failed')
    } finally {
      setBusy(false)
    }
  }

  const startVoiceCapture = async (purpose: 'login' | 'awaken') => {
    if (busy || voiceState !== 'idle') return
    if (!navigator.mediaDevices?.getUserMedia) {
      setErrorMsg(t('voice_mic_error'))
      return
    }
    setVoicePurpose(purpose)
    setErrorMsg(null)
    setUnknownReply(null)
    setVoiceFeedback(null)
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
        // optional visualizer
      }

      const mimeType = pickSupportedMimeType()
      const recorder = mimeType ? new MediaRecorder(stream, { mimeType }) : new MediaRecorder(stream)
      mediaRef.current = recorder

      recorder.ondataavailable = (ev) => {
        if (ev.data && ev.data.size > 0) chunksRef.current.push(ev.data)
      }

      recorder.onstop = async () => {
        const recordedType = recorder.mimeType || mimeType || 'audio/webm'
        const blob = new Blob(chunksRef.current, { type: recordedType })
        cleanupAudio()
        if (blob.size < 400) {
          setVoiceState('idle')
          return
        }
        setVoiceState('verifying')
        try {
          if (purpose === 'awaken') {
            const res = await api.voiceAwaken(blob)
            if (res.detected_language === 'ka' && lang !== 'ka') {
              setLang('ka')
            }
            setSessionToken(res.token)
            setMinted(res)
            setUnknownReply(null)
            setVoiceFeedback(null)
            return
          }
          const res = await api.voiceHandshake(blob)
          if (res.detected_language === 'ka' && lang !== 'ka') {
            setLang('ka')
          }
          if (res.status === 'authenticated' && res.token && res.user) {
            setSessionToken(res.token)
            onAuthenticated(res.user, res.agent_reply)
            return
          }
          setVoiceFeedback(res)
          if (res.transcript) {
            setMessage(res.extracted_code || res.transcript)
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

  const stopVoiceCapture = () => {
    if (mediaRef.current && mediaRef.current.state !== 'inactive') {
      mediaRef.current.stop()
    }
  }

  const toggleVoiceCapture = (purpose: 'login' | 'awaken') => {
    if (voiceState === 'idle') {
      void startVoiceCapture(purpose)
    } else if (voiceState === 'recording' && voicePurpose === purpose) {
      stopVoiceCapture()
    }
  }

  const submitAwaken = async (overrideCode?: string) => {
    if (busy) return
    setBusy(true)
    setErrorMsg(null)
    try {
      const res = await api.awaken(
        displayName.trim() || (lang === 'ka' ? 'დირექტორი' : 'Director'),
        agentName.trim() || 'Atlas',
        overrideCode ?? (customCode.trim() || undefined),
      )
      setSessionToken(res.token)
      setMinted(res)
      setUnknownReply(null)
      setVoiceFeedback(null)
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : 'Could not awaken agent')
    } finally {
      setBusy(false)
    }
  }

  const copyCode = async (code: string) => {
    try {
      await navigator.clipboard.writeText(code)
      setCopied(true)
      setTimeout(() => setCopied(false), 1600)
    } catch {
      // ignore
    }
  }

  const bars = [0.55, 1.0, 0.78, 0.48, 0.85]

  return (
    <div className="relative flex min-h-dvh w-full max-w-full flex-col items-center justify-center overflow-x-clip px-4 pt-16 pb-12">
      {/* Top-right Language Switcher */}
      <div className="fixed top-[max(1rem,env(safe-area-inset-top))] right-4 z-20 sm:top-5 sm:right-5">
        <LanguageToggle />
      </div>

      <div className="w-full max-w-xl">
        <div className="flex flex-col items-center text-center">
          <div className="relative flex h-14 w-14 items-center justify-center">
            <span className="agent-pulse-ring absolute inset-0 rounded-full bg-amber-300/25" />
            <div className="relative flex h-12 w-12 items-center justify-center rounded-full border border-amber-300/35 bg-gradient-to-br from-amber-300/20 via-[#151821] to-emerald-400/20 shadow-[0_0_40px_rgba(245,185,82,0.2)]">
              <Sparkles className="h-5 w-5 text-amber-200" />
            </div>
          </div>

          <span
            className="mt-5 text-2xl tracking-tight text-[#F4F2EC]/80"
            style={{ fontFamily: 'var(--font-serif)' }}
          >
            do<span className="text-amber-300">.</span>
          </span>

          <h1
            className="mt-2 text-3xl sm:text-5xl leading-tight text-[#F4F2EC]"
            style={{ fontFamily: 'var(--font-serif)' }}
          >
            {minted ? t('gate_title_awake') : t('gate_title_unlock')}
          </h1>

          <p className="mt-2.5 max-w-md text-xs sm:text-sm leading-relaxed text-zinc-400">
            {minted ? minted.agent_reply : t('gate_subtitle')}
          </p>
        </div>

        <AnimatePresence mode="wait">
          {minted ? (
            <motion.div
              key="minted"
              initial={{ opacity: 0, y: 16, scale: 0.98 }}
              animate={{ opacity: 1, y: 0, scale: 1 }}
              exit={{ opacity: 0, y: -12 }}
              className="mt-8 overflow-hidden rounded-2xl border border-emerald-400/30 bg-[#12151C] shadow-[0_24px_70px_-30px_rgba(0,0,0,0.95)]"
            >
              <div className="h-[2px] w-full bg-gradient-to-r from-emerald-400 via-amber-300/70 to-transparent" />
              <div className="p-6 text-center">
                <p className="font-mono text-[10px] uppercase tracking-widest text-emerald-300/80">
                  {t('gate_minted_label')}
                </p>

                <div className="mt-4 flex items-center justify-center gap-2 rounded-xl border border-white/10 bg-[#0B0C0F] px-4 py-4 sm:px-5">
                  <KeyRound className="h-4 w-4 shrink-0 text-amber-300" />
                  <code className="min-w-0 break-all font-mono text-base sm:text-xl tracking-wide text-amber-200 select-all">
                    {minted.agent_code}
                  </code>
                </div>

                {minted.user.voice_enrolled && (
                  <div className="mt-3 inline-flex items-center gap-1.5 rounded-full border border-emerald-400/30 bg-emerald-400/12 px-3 py-1 text-[11px] font-medium text-emerald-200">
                    <AudioLines className="h-3.5 w-3.5 shrink-0" />
                    <span>{t('voice_awaken_enrolled_badge')}</span>
                  </div>
                )}

                <p className="mt-3 text-xs leading-relaxed text-zinc-400">{t('gate_minted_note')}</p>

                <div className="mt-6 flex flex-wrap items-center justify-center gap-2.5">
                  <button
                    type="button"
                    onClick={() => void copyCode(minted.agent_code)}
                    className="inline-flex items-center gap-1.5 rounded-xl border border-white/15 bg-white/[0.05] px-4 py-2.5 text-xs font-semibold text-[#F4F2EC] transition hover:bg-white/[0.1]"
                  >
                    {copied ? (
                      <Check className="h-3.5 w-3.5 text-emerald-400" />
                    ) : (
                      <Copy className="h-3.5 w-3.5" />
                    )}
                    <span>{copied ? t('gate_code_copied') : t('gate_copy_code')}</span>
                  </button>

                  <button
                    type="button"
                    onClick={() => onAuthenticated(minted.user, minted.agent_reply)}
                    className="inline-flex items-center gap-1.5 rounded-xl bg-amber-300 px-5 py-2.5 text-xs font-semibold text-[#0B0C0F] transition hover:bg-amber-200"
                  >
                    <span>{t('gate_enter_stage')}</span>
                    <ArrowRight className="h-3.5 w-3.5" />
                  </button>
                </div>
              </div>
            </motion.div>
          ) : (
            <motion.div
              key="gate"
              initial={{ opacity: 0, y: 12 }}
              animate={{ opacity: 1, y: 0 }}
              exit={{ opacity: 0, y: -12 }}
              className="mt-7 space-y-4"
            >
              {/* Primary AI Voice Login Orb / Bar (Works in Georgian & English on iOS/Android/Desktop!) */}
              <div className="rounded-2xl border border-amber-300/20 bg-[#12151C]/95 p-4 text-center shadow-[0_24px_60px_-30px_rgba(0,0,0,0.95)]">
                <button
                  type="button"
                  disabled={busy || voiceState === 'verifying' || (voiceState === 'recording' && voicePurpose !== 'login')}
                  onClick={() => toggleVoiceCapture('login')}
                  className={`relative flex w-full items-center justify-center gap-3 rounded-xl border px-4 py-3.5 text-xs sm:text-sm font-semibold transition active:scale-[0.99] disabled:opacity-60 ${
                    voiceState === 'recording' && voicePurpose === 'login'
                      ? 'border-emerald-400/70 bg-emerald-400/18 text-emerald-100 shadow-[0_0_32px_-6px_rgba(63,210,155,0.5)]'
                      : voiceState === 'verifying' && voicePurpose === 'login'
                        ? 'border-amber-300/50 bg-amber-300/15 text-amber-100'
                        : 'border-amber-300/35 bg-gradient-to-r from-amber-300/15 via-amber-300/10 to-emerald-400/10 text-amber-100 hover:border-amber-300/60 hover:bg-amber-300/20'
                  }`}
                >
                  {voiceState === 'verifying' && voicePurpose === 'login' ? (
                    <>
                      <Loader2 className="h-4 w-4 shrink-0 animate-spin text-amber-300" />
                      <span>{t('voice_login_verifying')}</span>
                    </>
                  ) : voiceState === 'recording' && voicePurpose === 'login' ? (
                    <>
                      <Square className="h-3.5 w-3.5 shrink-0 fill-current text-emerald-300" />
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
                      <span className="truncate">{t('voice_login_listening')}</span>
                    </>
                  ) : (
                    <>
                      <Mic className="h-4 w-4 shrink-0 text-amber-300" />
                      <span className="truncate">{t('voice_login_cta')}</span>
                      <AudioLines className="hidden h-4 w-4 shrink-0 text-emerald-300/80 sm:inline" />
                    </>
                  )}
                </button>
                <p className="mt-2 text-[11px] text-zinc-500">{t('voice_login_hint')}</p>
              </div>

              {/* Typed Code Handshake Input */}
              <div className="rounded-2xl border border-white/[0.1] bg-[#13151B]/95 p-2.5 sm:p-3 shadow-[0_24px_60px_-30px_rgba(0,0,0,0.95)] focus-within:border-amber-300/45 transition">
                <div className="flex min-w-0 items-center gap-1.5 sm:gap-2">
                  <input
                    type="text"
                    value={message}
                    onChange={(e) => setMessage(e.target.value)}
                    onKeyDown={(e) => {
                      if (e.key === 'Enter') void submitHandshake()
                    }}
                    placeholder={t('gate_placeholder')}
                    className="min-w-0 flex-1 bg-transparent px-2.5 py-2.5 text-sm sm:px-3 sm:text-base text-[#F4F2EC] placeholder:text-zinc-500 focus:outline-none"
                  />

                  <button
                    type="button"
                    disabled={!message.trim() || busy || voiceState !== 'idle'}
                    onClick={() => void submitHandshake()}
                    className="inline-flex h-10 shrink-0 items-center gap-1.5 rounded-xl bg-amber-300 px-3 sm:px-4 text-xs font-semibold text-[#0B0C0F] transition hover:bg-amber-200 disabled:opacity-40"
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
              </div>

              {errorMsg && <p className="break-words text-center text-xs text-rose-300">{errorMsg}</p>}

              {/* AI Voice Login Feedback Card */}
              <AnimatePresence>
                {voiceFeedback && (
                  <motion.div
                    initial={{ opacity: 0, y: 8 }}
                    animate={{ opacity: 1, y: 0 }}
                    exit={{ opacity: 0, y: -6 }}
                    className={`rounded-2xl border p-4 sm:p-5 ${
                      voiceFeedback.status === 'voice_mismatch'
                        ? 'border-rose-400/35 bg-rose-500/[0.07]'
                        : 'border-amber-300/25 bg-amber-300/[0.05]'
                    }`}
                  >
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      {voiceFeedback.status === 'voice_mismatch' && (
                        <span className="inline-flex items-center gap-1.5 rounded-full border border-rose-400/35 bg-rose-500/15 px-2.5 py-0.5 text-[10px] font-semibold uppercase text-rose-200">
                          <ShieldAlert className="h-3 w-3" />
                          {t('voice_login_mismatch_badge')}
                          {voiceFeedback.voice_score != null
                            ? ` · ${Math.round(voiceFeedback.voice_score * 100)}%`
                            : ''}
                        </span>
                      )}
                      {voiceFeedback.transcript && (
                        <span className="min-w-0 break-words font-mono text-[11px] text-zinc-400">
                          {t('voice_login_heard')} “{voiceFeedback.transcript}”
                        </span>
                      )}
                    </div>

                    <p className="mt-2 break-words text-xs leading-relaxed text-amber-100/95">
                      {voiceFeedback.agent_reply}
                    </p>

                    {voiceFeedback.status === 'unknown_code' && (
                      <div className="mt-3.5 flex flex-wrap items-center gap-2">
                        {voiceFeedback.extracted_code && voiceFeedback.extracted_code.length >= 6 && (
                          <button
                            type="button"
                            disabled={busy}
                            onClick={() => void submitAwaken(voiceFeedback.extracted_code!)}
                            className="rounded-xl bg-amber-300 px-3.5 py-2 text-xs font-semibold text-[#0B0C0F] transition hover:bg-amber-200"
                          >
                            {t('gate_wake_with')} “{voiceFeedback.extracted_code}”
                          </button>
                        )}
                        {voiceFeedback.suggested_code && (
                          <button
                            type="button"
                            disabled={busy}
                            onClick={() => void submitAwaken(voiceFeedback.suggested_code || undefined)}
                            className="rounded-xl border border-white/15 bg-white/[0.05] px-3.5 py-2 text-xs font-medium text-[#F4F2EC] transition hover:bg-white/[0.1]"
                          >
                            {t('gate_mint_fresh')} ({voiceFeedback.suggested_code})
                          </button>
                        )}
                      </div>
                    )}
                  </motion.div>
                )}
              </AnimatePresence>

              <AnimatePresence>
                {unknownReply && (
                  <motion.div
                    initial={{ opacity: 0, y: 8 }}
                    animate={{ opacity: 1, y: 0 }}
                    exit={{ opacity: 0, y: -6 }}
                    className="rounded-2xl border border-amber-300/25 bg-amber-300/[0.05] p-5"
                  >
                    <p className="break-words text-xs leading-relaxed text-amber-100/90">
                      {unknownReply.agent_reply}
                    </p>
                    <div className="mt-4 flex flex-wrap items-center gap-2">
                      {unknownReply.extracted_code && unknownReply.extracted_code.length >= 6 && (
                        <button
                          type="button"
                          disabled={busy}
                          onClick={() => void submitAwaken(unknownReply.extracted_code!)}
                          className="rounded-xl bg-amber-300 px-3.5 py-2 text-xs font-semibold text-[#0B0C0F] transition hover:bg-amber-200"
                        >
                          {t('gate_wake_with')} “{unknownReply.extracted_code}”
                        </button>
                      )}
                      <button
                        type="button"
                        disabled={busy}
                        onClick={() => void submitAwaken(unknownReply.suggested_code || undefined)}
                        className="rounded-xl border border-white/15 bg-white/[0.05] px-3.5 py-2 text-xs font-medium text-[#F4F2EC] transition hover:bg-white/[0.1]"
                      >
                        {t('gate_mint_fresh')} ({unknownReply.suggested_code})
                      </button>
                    </div>
                  </motion.div>
                )}
              </AnimatePresence>

              <div className="pt-2 text-center">
                {!awakenOpen ? (
                  <button
                    type="button"
                    onClick={() => {
                      setAwakenOpen(true)
                      setUnknownReply(null)
                      setVoiceFeedback(null)
                    }}
                    className="inline-flex items-center gap-1.5 text-xs text-zinc-400 transition hover:text-amber-200"
                  >
                    <span>{t('gate_first_time')}</span>
                    <ArrowRight className="h-3.5 w-3.5" />
                  </button>
                ) : (
                  <motion.div
                    initial={{ opacity: 0, y: 8 }}
                    animate={{ opacity: 1, y: 0 }}
                    className="rounded-2xl border border-white/[0.08] bg-[#12141B] p-5 text-left"
                  >
                    <div className="flex items-center justify-between">
                      <span className="font-mono text-[10px] uppercase tracking-widest text-emerald-300/80">
                        {t('gate_awaken_heading')}
                      </span>
                      <button
                        type="button"
                        onClick={() => setAwakenOpen(false)}
                        className="text-xs text-zinc-500 hover:text-zinc-300"
                      >
                        {t('gate_cancel')}
                      </button>
                    </div>

                    {/* Zero-Typing Voice Account Creation + Immediate Voiceprint Enrollment */}
                    <div className="mt-3.5 rounded-xl border border-emerald-400/25 bg-emerald-400/[0.05] p-3.5">
                      <button
                        type="button"
                        disabled={
                          busy ||
                          voiceState === 'verifying' ||
                          (voiceState === 'recording' && voicePurpose !== 'awaken')
                        }
                        onClick={() => toggleVoiceCapture('awaken')}
                        className={`flex w-full items-center justify-center gap-2.5 rounded-xl border px-3.5 py-3 text-xs font-semibold transition active:scale-[0.99] disabled:opacity-50 ${
                          voiceState === 'recording' && voicePurpose === 'awaken'
                            ? 'border-emerald-300 bg-emerald-400/25 text-emerald-50 shadow-[0_0_24px_-4px_rgba(63,210,155,0.5)]'
                            : voiceState === 'verifying' && voicePurpose === 'awaken'
                              ? 'border-amber-300/45 bg-amber-300/15 text-amber-100'
                              : 'border-emerald-400/45 bg-emerald-400/15 text-emerald-100 hover:bg-emerald-400/25'
                        }`}
                      >
                        {voiceState === 'verifying' && voicePurpose === 'awaken' ? (
                          <>
                            <Loader2 className="h-4 w-4 shrink-0 animate-spin text-amber-300" />
                            <span>{t('voice_awaken_creating')}</span>
                          </>
                        ) : voiceState === 'recording' && voicePurpose === 'awaken' ? (
                          <>
                            <Square className="h-3.5 w-3.5 shrink-0 fill-current text-emerald-200" />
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
                            <span className="truncate">{t('voice_awaken_listening')}</span>
                          </>
                        ) : (
                          <>
                            <Mic className="h-4 w-4 shrink-0 text-emerald-300" />
                            <span className="truncate">{t('voice_awaken_cta')}</span>
                          </>
                        )}
                      </button>
                      <p className="mt-2 break-words text-center text-[11px] text-zinc-400">
                        {t('voice_awaken_example')}
                      </p>
                    </div>

                    <div className="my-3.5 flex items-center gap-2 text-[10px] uppercase tracking-widest text-zinc-600">
                      <span className="h-[1px] flex-1 bg-white/[0.07]" />
                      <span>{t('voice_awaken_or_type')}</span>
                      <span className="h-[1px] flex-1 bg-white/[0.07]" />
                    </div>

                    <div className="grid gap-3 sm:grid-cols-2">
                      <div>
                        <label className="text-[11px] text-zinc-400">{t('gate_call_you')}</label>
                        <input
                          type="text"
                          value={displayName}
                          onChange={(e) => setDisplayName(e.target.value)}
                          placeholder={t('gate_call_you_ph')}
                          className="mt-1 w-full rounded-xl border border-white/10 bg-[#0B0C0F] px-3 py-2 text-xs text-[#F4F2EC] placeholder:text-zinc-600 focus:border-amber-300/40 focus:outline-none"
                        />
                      </div>
                      <div>
                        <label className="text-[11px] text-zinc-400">{t('gate_agent_name')}</label>
                        <input
                          type="text"
                          value={agentName}
                          onChange={(e) => setAgentName(e.target.value)}
                          placeholder="Atlas"
                          className="mt-1 w-full rounded-xl border border-white/10 bg-[#0B0C0F] px-3 py-2 text-xs text-[#F4F2EC] placeholder:text-zinc-600 focus:border-amber-300/40 focus:outline-none"
                        />
                      </div>
                    </div>

                    <div className="mt-3">
                      <label className="text-[11px] text-zinc-400">
                        {t('gate_custom_code')}{' '}
                        <span className="text-zinc-600">{t('gate_custom_code_opt')}</span>
                      </label>
                      <input
                        type="text"
                        value={customCode}
                        onChange={(e) => setCustomCode(e.target.value)}
                        onKeyDown={(e) => {
                          if (e.key === 'Enter') void submitAwaken()
                        }}
                        placeholder={t('gate_custom_code_ph')}
                        className="mt-1 w-full rounded-xl border border-white/10 bg-[#0B0C0F] px-3 py-2 text-xs text-[#F4F2EC] placeholder:text-zinc-600 focus:border-amber-300/40 focus:outline-none"
                      />
                    </div>

                    <div className="mt-4 flex justify-end">
                      <button
                        type="button"
                        disabled={busy}
                        onClick={() => void submitAwaken()}
                        className="inline-flex items-center gap-1.5 rounded-xl bg-emerald-400 px-4 py-2 text-xs font-semibold text-[#0B0C0F] transition hover:bg-emerald-300 disabled:opacity-40"
                      >
                        {busy ? (
                          <Loader2 className="h-3.5 w-3.5 animate-spin" />
                        ) : (
                          <Sparkles className="h-3.5 w-3.5" />
                        )}
                        <span>{t('gate_awaken_btn')}</span>
                      </button>
                    </div>
                  </motion.div>
                )}
              </div>
            </motion.div>
          )}
        </AnimatePresence>
      </div>
    </div>
  )
}
