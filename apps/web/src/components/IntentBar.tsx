import { useRef, useState } from 'react'
import { ArrowUpRight, Camera, Eye, Loader2, Paperclip, Sparkles, X, Zap } from 'lucide-react'
import { motion, AnimatePresence } from 'motion/react'
import {
  api,
  type AttachmentMeta,
  type AutonomyLevel,
  type SnapMode,
  type SnapResultResponse,
} from '../api/client'
import { useI18n } from '../i18n/LanguageContext'
import { VoiceRecorderButton } from './VoiceRecorderButton'

interface IntentBarProps {
  onDropIntent: (intent: string, autonomy: AutonomyLevel, attachments: AttachmentMeta[]) => Promise<void>
  onSnapResult?: (res: SnapResultResponse) => void
}

export function IntentBar({ onDropIntent, onSnapResult }: IntentBarProps) {
  const { t } = useI18n()
  const [text, setText] = useState('')
  const [autonomy, setAutonomy] = useState<AutonomyLevel>('prep')
  const [attachments, setAttachments] = useState<AttachmentMeta[]>([])
  const [uploading, setUploading] = useState(false)
  const [submitting, setSubmitting] = useState(false)
  const [dragOver, setDragOver] = useState(false)
  const [voiceError, setVoiceError] = useState<string | null>(null)
  const [snapFile, setSnapFile] = useState<File | null>(null)
  const [snapPreviewUrl, setSnapPreviewUrl] = useState<string | null>(null)
  const [snapMode, setSnapMode] = useState<SnapMode>('auto')
  const [snapping, setSnapping] = useState(false)
  const fileRef = useRef<HTMLInputElement>(null)
  const snapRef = useRef<HTMLInputElement>(null)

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

  const handlePickSnap = (files: FileList | null) => {
    if (!files || files.length === 0) return
    const file = files[0]
    if (snapPreviewUrl) URL.revokeObjectURL(snapPreviewUrl)
    setSnapFile(file)
    setSnapPreviewUrl(URL.createObjectURL(file))
    setVoiceError(null)
  }

  const clearSnap = () => {
    if (snapPreviewUrl) URL.revokeObjectURL(snapPreviewUrl)
    setSnapFile(null)
    setSnapPreviewUrl(null)
    if (snapRef.current) snapRef.current.value = ''
  }

  const submitSnap = async () => {
    if (!snapFile || snapping) return
    setSnapping(true)
    setVoiceError(null)
    try {
      const res = await api.snapImage(snapFile, {
        mode: snapMode,
        instruction: text.trim(),
      })
      setText('')
      clearSnap()
      onSnapResult?.(res)
    } catch (err) {
      setVoiceError(err instanceof Error ? err.message : 'Vision Snap failed')
    } finally {
      setSnapping(false)
    }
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
      <div className="p-3.5 sm:p-5">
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
          className="w-full min-w-0 resize-none bg-transparent text-[15px] sm:text-base text-[#F4F2EC] placeholder:text-zinc-500 focus:outline-none leading-relaxed"
        />

        <AnimatePresence>
          {snapFile && snapPreviewUrl && (
            <motion.div
              initial={{ opacity: 0, height: 0 }}
              animate={{ opacity: 1, height: 'auto' }}
              exit={{ opacity: 0, height: 0 }}
              className="mt-2.5 overflow-hidden rounded-xl border border-amber-300/30 bg-amber-300/[0.05] p-3"
            >
              <div className="flex flex-wrap items-center gap-3">
                <img
                  src={snapPreviewUrl}
                  alt="Snap preview"
                  className="h-14 w-14 shrink-0 rounded-lg border border-white/15 object-cover"
                />
                <div className="min-w-0 flex-1 space-y-2">
                  <div className="flex flex-wrap items-center gap-1">
                    {(
                      [
                        { id: 'auto', label: t('snap_mode_auto') },
                        { id: 'note', label: t('snap_mode_note') },
                        { id: 'calendar', label: t('snap_mode_calendar') },
                        { id: 'mission', label: t('snap_mode_mission') },
                      ] as const
                    ).map((m) => (
                      <button
                        key={m.id}
                        type="button"
                        onClick={() => setSnapMode(m.id)}
                        className={`rounded-full px-2.5 py-0.5 text-[11px] font-medium transition ${
                          snapMode === m.id
                            ? 'bg-amber-300 text-[#0B0C0F]'
                            : 'border border-white/10 bg-black/30 text-zinc-300 hover:text-white'
                        }`}
                      >
                        {m.label}
                      </button>
                    ))}
                  </div>
                  <div className="flex items-center gap-2">
                    <button
                      type="button"
                      disabled={snapping}
                      onClick={() => void submitSnap()}
                      className="inline-flex items-center gap-1.5 rounded-full bg-emerald-400 px-3 py-1 text-xs font-semibold text-[#0B0C0F] transition hover:bg-emerald-300 disabled:opacity-50"
                    >
                      {snapping ? (
                        <>
                          <Loader2 className="h-3.5 w-3.5 animate-spin" />
                          <span>{t('snap_analyzing')}</span>
                        </>
                      ) : (
                        <>
                          <Sparkles className="h-3.5 w-3.5" />
                          <span>{t('snap_send')}</span>
                        </>
                      )}
                    </button>
                    <button
                      type="button"
                      disabled={snapping}
                      onClick={clearSnap}
                      className="rounded-full p-1 text-zinc-400 hover:text-white"
                    >
                      <X className="h-4 w-4" />
                    </button>
                  </div>
                </div>
              </div>
            </motion.div>
          )}
        </AnimatePresence>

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
                  className="inline-flex max-w-full items-center gap-1.5 rounded-full border border-white/10 bg-white/[0.05] px-3 py-1 text-xs text-zinc-300"
                >
                  <Paperclip className="h-3 w-3 shrink-0 text-amber-300" />
                  <span className="max-w-[160px] truncate">{att.filename}</span>
                  <button
                    type="button"
                    onClick={() => setAttachments((prev) => prev.filter((a) => a.key !== att.key))}
                    className="shrink-0 text-zinc-400 hover:text-white"
                  >
                    <X className="h-3 w-3" />
                  </button>
                </span>
              ))}
            </motion.div>
          )}
        </AnimatePresence>

        <div className="mt-3 flex flex-col gap-2.5 border-t border-white/[0.06] pt-3 sm:flex-row sm:flex-wrap sm:items-center sm:justify-between sm:gap-3">
          <div className="flex w-full min-w-0 items-center gap-1.5 sm:w-auto">
            <span className="mr-1 hidden shrink-0 text-[11px] font-medium uppercase tracking-wider text-zinc-500 sm:inline">
              {t('agency')}
            </span>
            <div className="grid w-full grid-cols-3 rounded-full border border-white/[0.08] bg-[#0B0C0F] p-0.5 sm:inline-flex sm:w-auto">
              {AUTONOMY_MODES.map((m) => {
                const Icon = m.icon
                const active = autonomy === m.id
                return (
                  <button
                    key={m.id}
                    type="button"
                    title={m.hint}
                    onClick={() => setAutonomy(m.id)}
                    className={`relative flex min-w-0 items-center justify-center gap-1 rounded-full px-2 py-1.5 text-[11px] font-medium transition-colors sm:gap-1.5 sm:px-3 sm:py-1 sm:text-xs ${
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
                    <Icon className="relative z-10 h-3 w-3 shrink-0" />
                    <span className="relative z-10 truncate">{m.label}</span>
                  </button>
                )
              })}
            </div>
          </div>

          <div className="flex w-full items-center justify-between gap-2 sm:w-auto sm:justify-end">
            <div className="flex items-center gap-1.5">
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
                ref={snapRef}
                type="file"
                accept="image/*"
                capture="environment"
                className="hidden"
                onChange={(e) => handlePickSnap(e.target.files)}
              />
              <button
                type="button"
                onClick={() => snapRef.current?.click()}
                disabled={snapping}
                title={t('snap_btn_title')}
                aria-label={t('snap_btn_title')}
                className="inline-flex h-8 items-center gap-1.5 rounded-full border border-emerald-400/25 bg-emerald-400/[0.08] px-2.5 text-xs text-emerald-200 transition hover:border-emerald-400/50 hover:bg-emerald-400/[0.16] disabled:opacity-50 sm:h-auto sm:px-3 sm:py-1.5"
              >
                <Camera className="h-3.5 w-3.5 shrink-0" />
                <span className="hidden sm:inline">Snap</span>
              </button>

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
                aria-label={t('attach')}
                className="inline-flex h-8 items-center gap-1.5 rounded-full border border-white/[0.08] bg-white/[0.03] px-2.5 text-xs text-zinc-300 transition hover:border-white/20 hover:bg-white/[0.07] disabled:opacity-50 sm:h-auto sm:px-3 sm:py-1.5"
              >
                <Paperclip className="h-3.5 w-3.5 shrink-0" />
                <span className="hidden sm:inline">{uploading ? t('uploading') : t('attach')}</span>
              </button>
            </div>

            <button
              type="button"
              onClick={() => void submit()}
              disabled={!text.trim() || submitting}
              className="inline-flex shrink-0 items-center gap-1.5 rounded-full bg-amber-300 px-3.5 py-1.5 text-xs font-semibold text-[#0B0C0F] transition hover:bg-amber-200 disabled:cursor-not-allowed disabled:opacity-40 sm:px-4"
            >
              <span>{submitting ? t('delegating') : t('delegate')}</span>
              <ArrowUpRight className="h-3.5 w-3.5 shrink-0" />
            </button>
          </div>
        </div>
        {voiceError && <p className="mt-2 break-words text-xs text-rose-300">{voiceError}</p>}
      </div>
    </div>
  )
}
