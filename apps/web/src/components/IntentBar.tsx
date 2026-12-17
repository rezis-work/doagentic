import { useRef, useState } from 'react'
import { ArrowUpRight, Eye, Paperclip, Sparkles, X, Zap } from 'lucide-react'
import { motion, AnimatePresence } from 'motion/react'
import { api, type AttachmentMeta, type AutonomyLevel } from '../api/client'
import { useI18n } from '../i18n/LanguageContext'
import { VoiceRecorderButton } from './VoiceRecorderButton'

interface IntentBarProps {
  onDropIntent: (intent: string, autonomy: AutonomyLevel, attachments: AttachmentMeta[]) => Promise<void>
}

export function IntentBar({ onDropIntent }: IntentBarProps) {
  const { t } = useI18n()
  const [text, setText] = useState('')
  const [autonomy, setAutonomy] = useState<AutonomyLevel>('prep')
  const [attachments, setAttachments] = useState<AttachmentMeta[]>([])
  const [uploading, setUploading] = useState(false)
  const [submitting, setSubmitting] = useState(false)
  const [dragOver, setDragOver] = useState(false)
  const [voiceError, setVoiceError] = useState<string | null>(null)
  const fileRef = useRef<HTMLInputElement>(null)

  const AUTONOMY_MODES = [
    { id: 'watch' as const, label: t('autonomy_watch'), hint: t('autonomy_watch_hint'), icon: Eye },
    { id: 'prep' as const, label: t('autonomy_prep'), hint: t('autonomy_prep_hint'), icon: Sparkles },
    { id: 'handle' as const, label: t('autonomy_handle'), hint: t('autonomy_handle_hint'), icon: Zap },
  ]

  const handleFiles = async (files: FileList | null) => {
    if (!files || files.length === 0) return
    setUploading(true)
    try {
      const uploaded: AttachmentMeta[] = []
      for (const file of Array.from(files).slice(0, 3)) {
        const meta = await api.uploadAttachment(file)
        uploaded.push(meta)
      }
      setAttachments((prev) => [...prev, ...uploaded])
    } catch (err) {
      console.error('Upload failed', err)
    } finally {
      setUploading(false)
    }
  }

  const submit = async (overrideText?: string) => {
    const trimmed = (overrideText ?? text).trim()
    if (!trimmed || submitting) return
    setSubmitting(true)
    setVoiceError(null)
    try {
      await onDropIntent(trimmed, autonomy, attachments)
      setText('')
      setAttachments([])
    } finally {
      setSubmitting(false)
    }
  }

  const handleVoiceTranscript = async (spoken: string) => {
    setVoiceError(null)
    const combined = text.trim() ? `${text.trim()} ${spoken}` : spoken
    await submit(combined)
  }

  return (
    <div
      onDragOver={(e) => {
        e.preventDefault()
        setDragOver(true)
      }}
      onDragLeave={() => setDragOver(false)}
      onDrop={(e) => {
        e.preventDefault()
        setDragOver(false)
        void handleFiles(e.dataTransfer.files)
      }}
      className={`relative rounded-2xl border transition-all duration-300 ${
        dragOver
          ? 'border-amber-400/70 bg-amber-400/[0.06] shadow-[0_0_40px_-10px_rgba(245,185,82,0.35)]'
          : 'border-white/[0.09] bg-[#13151B]/90 shadow-[0_20px_60px_-25px_rgba(0,0,0,0.85)] focus-within:border-amber-300/40'
      }`}
    >
      <div className="p-4 sm:p-5">
        <textarea
          value={text}
          onChange={(e) => setText(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === 'Enter' && !e.shiftKey) {
              e.preventDefault()
              void submit()
            }
          }}
          rows={2}
          placeholder={t('intent_placeholder')}
          className="w-full resize-none bg-transparent text-[15px] sm:text-base text-[#F4F2EC] placeholder:text-zinc-500 focus:outline-none leading-relaxed"
        />

        <AnimatePresence>
          {attachments.length > 0 && (
            <motion.div
              initial={{ opacity: 0, height: 0 }}
              animate={{ opacity: 1, height: 'auto' }}
              exit={{ opacity: 0, height: 0 }}
              className="flex flex-wrap gap-2 pt-2"
            >
              {attachments.map((att) => (
                <span
                  key={att.key}
                  className="inline-flex items-center gap-1.5 rounded-full border border-white/10 bg-white/[0.05] px-3 py-1 text-xs text-zinc-300"
                >
                  <Paperclip className="h-3 w-3 text-amber-300" />
                  <span className="max-w-[180px] truncate">{att.filename}</span>
                  <button
                    type="button"
                    onClick={() => setAttachments((prev) => prev.filter((a) => a.key !== att.key))}
                    className="text-zinc-400 hover:text-white"
                  >
                    <X className="h-3 w-3" />
                  </button>
                </span>
              ))}
            </motion.div>
          )}
        </AnimatePresence>

        <div className="mt-3 flex flex-wrap items-center justify-between gap-3 border-t border-white/[0.06] pt-3">
          <div className="flex items-center gap-1.5">
            <span className="mr-1 hidden text-[11px] font-medium uppercase tracking-wider text-zinc-500 sm:inline">
              {t('agency')}
            </span>
            <div className="inline-flex rounded-full border border-white/[0.08] bg-[#0B0C0F] p-0.5">
              {AUTONOMY_MODES.map((m) => {
                const Icon = m.icon
                const active = autonomy === m.id
                return (
                  <button
                    key={m.id}
                    type="button"
                    title={m.hint}
                    onClick={() => setAutonomy(m.id)}
                    className={`relative flex items-center gap-1.5 rounded-full px-2.5 sm:px-3 py-1 text-xs font-medium transition-colors ${
                      active ? 'text-[#0B0C0F]' : 'text-zinc-400 hover:text-zinc-200'
                    }`}
                  >
                    {active && (
                      <motion.span
                        layoutId="autonomy-pill"
                        transition={{ type: 'spring', stiffness: 450, damping: 32 }}
                        className="absolute inset-0 rounded-full bg-[#F4F2EC]"
                      />
                    )}
                    <Icon className="relative z-10 h-3 w-3" />
                    <span className="relative z-10">{m.label}</span>
                  </button>
                )
              })}
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <VoiceRecorderButton
              variant="pill"
              disabled={submitting}
              onTranscript={handleVoiceTranscript}
              onError={(msg) => {
                setVoiceError(msg)
                setTimeout(() => setVoiceError(null), 5000)
              }}
            />

            <input
              ref={fileRef}
              type="file"
              multiple
              accept="image/*,.txt,.md,.json,.csv"
              className="hidden"
              onChange={(e) => void handleFiles(e.target.files)}
            />
            <button
              type="button"
              onClick={() => fileRef.current?.click()}
              disabled={uploading}
              className="inline-flex items-center gap-1.5 rounded-full border border-white/[0.08] bg-white/[0.03] px-3 py-1.5 text-xs text-zinc-300 transition hover:border-white/20 hover:bg-white/[0.07] disabled:opacity-50"
            >
              <Paperclip className="h-3.5 w-3.5" />
              <span className="hidden sm:inline">{uploading ? t('uploading') : t('attach')}</span>
            </button>

            <button
              type="button"
              onClick={() => void submit()}
              disabled={!text.trim() || submitting}
              className="inline-flex items-center gap-1.5 rounded-full bg-amber-300 px-4 py-1.5 text-xs font-semibold text-[#0B0C0F] transition hover:bg-amber-200 disabled:cursor-not-allowed disabled:opacity-40"
            >
              <span>{submitting ? t('delegating') : t('delegate')}</span>
              <ArrowUpRight className="h-3.5 w-3.5" />
            </button>
          </div>
        </div>
        {voiceError && <p className="mt-2 text-xs text-rose-300">{voiceError}</p>}
      </div>
    </div>
  )
}
