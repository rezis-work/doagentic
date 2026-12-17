import { useEffect, useRef, useState } from 'react'
import { Loader2, Mic, Square } from 'lucide-react'
import { api } from '../api/client'
import { useI18n } from '../i18n/LanguageContext'

interface VoiceRecorderButtonProps {
  onTranscript: (text: string) => void | Promise<void>
  onError?: (msg: string) => void
  variant?: 'pill' | 'compact' | 'fab'
  disabled?: boolean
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

export function VoiceRecorderButton({
  onTranscript,
  onError,
  variant = 'pill',
  disabled = false,
}: VoiceRecorderButtonProps) {
  const { t } = useI18n()
  const [state, setState] = useState<'idle' | 'recording' | 'transcribing'>('idle')
  const [level, setLevel] = useState(0)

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
    setLevel(0)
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

  const startRecording = async () => {
    if (disabled || state !== 'idle') return
    if (!navigator.mediaDevices?.getUserMedia) {
      onError?.(t('voice_mic_error'))
      return
    }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true })
      streamRef.current = stream
      chunksRef.current = []

      // Live microphone volume meter for animated waveform bars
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
          const avg = sum / data.length / 255
          setLevel(Math.min(1, avg * 2.4))
          rafRef.current = requestAnimationFrame(tick)
        }
        tick()
      } catch {
        // Visualizer optional
      }

      const mimeType = pickSupportedMimeType()
      const recorder = mimeType ? new MediaRecorder(stream, { mimeType }) : new MediaRecorder(stream)
      mediaRef.current = recorder

      recorder.ondataavailable = (ev) => {
        if (ev.data && ev.data.size > 0) {
          chunksRef.current.push(ev.data)
        }
      }

      recorder.onstop = async () => {
        const recordedType = recorder.mimeType || mimeType || 'audio/webm'
        const blob = new Blob(chunksRef.current, { type: recordedType })
        cleanupAudio()
        if (blob.size < 250) {
          setState('idle')
          return
        }
        setState('transcribing')
        try {
          const res = await api.transcribeVoice(blob)
          if (res.text.trim()) {
            await onTranscript(res.text.trim())
          }
        } catch (err) {
          onError?.(err instanceof Error ? err.message : t('voice_mic_error'))
        } finally {
          setState('idle')
        }
      }

      recorder.start()
      setState('recording')
    } catch {
      cleanupAudio()
      setState('idle')
      onError?.(t('voice_mic_error'))
    }
  }

  const stopRecording = () => {
    if (mediaRef.current && mediaRef.current.state !== 'inactive') {
      mediaRef.current.stop()
    }
  }

  const handleClick = () => {
    if (state === 'idle') {
      void startRecording()
    } else if (state === 'recording') {
      stopRecording()
    }
  }

  const bars = [0.55, 1.0, 0.75, 0.45]

  if (variant === 'fab') {
    return (
      <button
        type="button"
        disabled={disabled || state === 'transcribing'}
        onClick={handleClick}
        aria-label={state === 'recording' ? t('voice_listening') : t('voice_speak')}
        className={`relative -mt-5 flex h-13 w-13 items-center justify-center rounded-full border shadow-xl transition active:scale-95 ${
          state === 'recording'
            ? 'border-emerald-300 bg-emerald-400 text-[#0B0C0F] shadow-[0_0_28px_rgba(63,210,155,0.55)]'
            : state === 'transcribing'
              ? 'border-amber-300/60 bg-amber-300/20 text-amber-200'
              : 'border-amber-300/50 bg-gradient-to-br from-amber-300 to-amber-400 text-[#0B0C0F] shadow-[0_6px_24px_rgba(245,185,82,0.35)]'
        }`}
      >
        {state === 'recording' && (
          <span className="agent-pulse-ring absolute inset-0 rounded-full bg-emerald-400/50" />
        )}
        {state === 'transcribing' ? (
          <Loader2 className="h-5 w-5 animate-spin" />
        ) : state === 'recording' ? (
          <Square className="relative z-10 h-4 w-4 fill-current" />
        ) : (
          <Mic className="h-5 w-5" />
        )}
      </button>
    )
  }

  if (variant === 'compact') {
    return (
      <button
        type="button"
        disabled={disabled || state === 'transcribing'}
        onClick={handleClick}
        title={t('voice_nudge_title')}
        className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-xs transition disabled:opacity-40 ${
          state === 'recording'
            ? 'border-emerald-400/60 bg-emerald-400/20 text-emerald-200'
            : 'border-white/[0.08] bg-transparent text-zinc-400 hover:border-amber-300/40 hover:text-amber-200'
        }`}
      >
        {state === 'transcribing' ? (
          <Loader2 className="h-3 w-3 animate-spin text-amber-300" />
        ) : state === 'recording' ? (
          <Square className="h-2.5 w-2.5 fill-current text-emerald-300" />
        ) : (
          <Mic className="h-3 w-3" />
        )}
        {state === 'recording' && (
          <span className="flex h-3 items-center gap-0.5">
            {bars.map((mult, idx) => (
              <span
                key={idx}
                style={{ height: `${Math.max(25, Math.round((0.25 + level * mult) * 100))}%` }}
                className="w-0.5 rounded-full bg-emerald-300 transition-all duration-75"
              />
            ))}
          </span>
        )}
      </button>
    )
  }

  // Default 'pill' variant inside IntentBar
  return (
    <button
      type="button"
      disabled={disabled || state === 'transcribing'}
      onClick={handleClick}
      className={`relative inline-flex items-center gap-2 rounded-full border px-3.5 py-1.5 text-xs font-medium transition disabled:opacity-50 ${
        state === 'recording'
          ? 'border-emerald-400/60 bg-emerald-400/18 text-emerald-100 shadow-[0_0_24px_-4px_rgba(63,210,155,0.45)]'
          : state === 'transcribing'
            ? 'border-amber-300/40 bg-amber-300/12 text-amber-100'
            : 'border-amber-300/25 bg-amber-300/[0.08] text-amber-100 hover:border-amber-300/50 hover:bg-amber-300/15'
      }`}
    >
      {state === 'transcribing' ? (
        <>
          <Loader2 className="h-3.5 w-3.5 animate-spin" />
          <span>{t('voice_transcribing')}</span>
        </>
      ) : state === 'recording' ? (
        <>
          <Square className="h-3 w-3 fill-current text-emerald-300" />
          <span className="flex h-3.5 items-center gap-0.5">
            {bars.map((mult, idx) => (
              <span
                key={idx}
                style={{ height: `${Math.max(22, Math.round((0.22 + level * mult) * 100))}%` }}
                className="w-0.5 rounded-full bg-emerald-300 transition-all duration-75"
              />
            ))}
          </span>
          <span>{t('voice_listening')}</span>
        </>
      ) : (
        <>
          <Mic className="h-3.5 w-3.5 text-amber-300" />
          <span>{t('voice_speak')}</span>
        </>
      )}
    </button>
  )
}
