import { useEffect, useRef, useState } from 'react'
import { Loader2, Square, Volume2 } from 'lucide-react'
import { api, type VoiceName } from '../api/client'
import { useI18n } from '../i18n/LanguageContext'

interface SpeakButtonProps {
  text: string
  voice?: VoiceName
  isPublicGate?: boolean
  label?: string
  compact?: boolean
  autoPlayKey?: string | null
  className?: string
}

export function SpeakButton({
  text,
  voice = 'nova',
  isPublicGate = false,
  label,
  compact = false,
  autoPlayKey = null,
  className = '',
}: SpeakButtonProps) {
  const { t } = useI18n()
  const [state, setState] = useState<'idle' | 'loading' | 'playing'>('idle')
  const audioRef = useRef<HTMLAudioElement | null>(null)
  const urlRef = useRef<string | null>(null)
  const lastAutoKeyRef = useRef<string | null>(null)

  const stop = () => {
    if (audioRef.current) {
      audioRef.current.pause()
      audioRef.current.currentTime = 0
      audioRef.current = null
    }
    if (urlRef.current) {
      URL.revokeObjectURL(urlRef.current)
      urlRef.current = null
    }
    setState('idle')
  }

  useEffect(() => {
    return () => {
      if (audioRef.current) {
        audioRef.current.pause()
      }
      if (urlRef.current) {
        URL.revokeObjectURL(urlRef.current)
      }
    }
  }, [])

  const play = async () => {
    const cleaned = (text || '').trim()
    if (!cleaned) return
    if (state === 'playing') {
      stop()
      return
    }
    setState('loading')
    try {
      const blob = await api.speakText(cleaned, voice, isPublicGate)
      const url = URL.createObjectURL(blob)
      urlRef.current = url
      const audio = new Audio(url)
      audioRef.current = audio
      audio.onended = () => stop()
      audio.onerror = () => stop()
      await audio.play()
      setState('playing')
    } catch {
      stop()
    }
  }

  useEffect(() => {
    if (autoPlayKey && autoPlayKey !== lastAutoKeyRef.current && text.trim()) {
      lastAutoKeyRef.current = autoPlayKey
      void play()
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [autoPlayKey])

  return (
    <button
      type="button"
      onClick={() => void play()}
      disabled={state === 'loading' || !text.trim()}
      title={state === 'playing' ? t('speak_stop') : label || t('speak_read_aloud')}
      className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1.5 text-xs font-medium transition disabled:opacity-50 ${
        state === 'playing'
          ? 'border-emerald-400/50 bg-emerald-400/18 text-emerald-100'
          : 'border-white/[0.1] bg-white/[0.04] text-zinc-200 hover:border-amber-300/40 hover:text-amber-100'
      } ${className}`}
    >
      {state === 'loading' ? (
        <Loader2 className="h-3.5 w-3.5 animate-spin text-amber-300" />
      ) : state === 'playing' ? (
        <Square className="h-3 w-3 fill-emerald-300 text-emerald-300" />
      ) : (
        <Volume2 className="h-3.5 w-3.5 text-amber-300" />
      )}
      {!compact && (
        <span>
          {state === 'loading'
            ? t('briefing_loading_audio')
            : state === 'playing'
              ? t('speak_stop')
              : label || t('speak_read_aloud')}
        </span>
      )}
    </button>
  )
}
