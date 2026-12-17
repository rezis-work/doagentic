import { useMemo, useState } from 'react'
import {
  ArrowLeft,
  Check,
  CheckSquare,
  Copy,
  Edit3,
  FileText,
  Loader2,
  Pin,
  PinOff,
  Search,
  Share2,
  Sparkles,
  Square,
  StickyNote,
  Trash2,
  Wand2,
  X,
} from 'lucide-react'
import {
  api,
  type NoteAccent,
  type NoteCategory,
  type QuickNote,
} from '../api/client'
import { useI18n } from '../i18n/LanguageContext'
import { NoteMarkdown } from './NoteMarkdown'
import { SpeakButton } from './SpeakButton'
import { VoiceRecorderButton } from './VoiceRecorderButton'

interface NotesWorkspaceProps {
  notes: QuickNote[]
  onNotesChange: (nextNotes: QuickNote[]) => void
  onBack: () => void
  onSendToAgent: (intent: string) => void
}

const ACCENT_STYLES: Record<
  NoteAccent,
  { bar: string; border: string; badge: string; dot: string; glow: string }
> = {
  amber: {
    bar: 'from-amber-300/80 via-amber-400/40 to-transparent',
    border: 'hover:border-amber-300/35',
    badge: 'border-amber-300/25 bg-amber-300/10 text-amber-200',
    dot: 'bg-amber-300',
    glow: 'border-amber-300/30 bg-amber-300/[0.04]',
  },
  emerald: {
    bar: 'from-emerald-400/80 via-emerald-400/35 to-transparent',
    border: 'hover:border-emerald-400/35',
    badge: 'border-emerald-400/25 bg-emerald-400/10 text-emerald-200',
    dot: 'bg-emerald-400',
    glow: 'border-emerald-400/30 bg-emerald-400/[0.04]',
  },
  violet: {
    bar: 'from-violet-400/80 via-violet-400/35 to-transparent',
    border: 'hover:border-violet-400/35',
    badge: 'border-violet-400/25 bg-violet-400/10 text-violet-200',
    dot: 'bg-violet-400',
    glow: 'border-violet-400/30 bg-violet-400/[0.04]',
  },
  sky: {
    bar: 'from-sky-400/80 via-sky-400/35 to-transparent',
    border: 'hover:border-sky-400/35',
    badge: 'border-sky-400/25 bg-sky-400/10 text-sky-200',
    dot: 'bg-sky-400',
    glow: 'border-sky-400/30 bg-sky-400/[0.04]',
  },
  rose: {
    bar: 'from-rose-400/80 via-rose-400/35 to-transparent',
    border: 'hover:border-rose-400/35',
    badge: 'border-rose-400/25 bg-rose-400/10 text-rose-200',
    dot: 'bg-rose-400',
    glow: 'border-rose-400/30 bg-rose-400/[0.04]',
  },
}

const ACCENT_OPTIONS: NoteAccent[] = ['amber', 'emerald', 'violet', 'sky', 'rose']

type FilterMode = 'all' | 'pinned' | NoteCategory

export function NotesWorkspace({
  notes,
  onNotesChange,
  onBack,
  onSendToAgent,
}: NotesWorkspaceProps) {
  const { t, lang } = useI18n()

  // Quick capture state
  const [titleInput, setTitleInput] = useState('')
  const [bodyInput, setBodyInput] = useState('')
  const [enhanceWithAi, setEnhanceWithAi] = useState(true)
  const [pickedAccent, setPickedAccent] = useState<NoteAccent | null>(null)
  const [creating, setCreating] = useState(false)
  const [errorMsg, setErrorMsg] = useState<string | null>(null)

  // Search & filter state
  const [query, setQuery] = useState('')
  const [filter, setFilter] = useState<FilterMode>('all')

  // Reader / Editor state
  const [selectedId, setSelectedId] = useState<string | null>(null)
  const [editing, setEditing] = useState(false)
  const [editTitle, setEditTitle] = useState('')
  const [editRaw, setEditRaw] = useState('')
  const [showRaw, setShowRaw] = useState(false)
  const [busyId, setBusyId] = useState<string | null>(null)
  const [copiedId, setCopiedId] = useState<string | null>(null)
  const [sharedNoteId, setSharedNoteId] = useState<string | null>(null)

  const handleShareNote = async (note: QuickNote) => {
    setBusyId(note.id)
    try {
      const res = await api.createShare('note', note.id)
      await navigator.clipboard.writeText(res.share_url).catch(() => {})
      setSharedNoteId(note.id)
      setTimeout(() => setSharedNoteId((cur) => (cur === note.id ? null : cur)), 2600)
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : 'Could not share note')
    } finally {
      setBusyId(null)
    }
  }

  const selectedNote = useMemo(
    () => notes.find((n) => n.id === selectedId) || null,
    [notes, selectedId],
  )

  const categoryLabel = (cat: NoteCategory) => {
    const map: Record<NoteCategory, string> = {
      note: t('notes_cat_note'),
      idea: t('notes_cat_idea'),
      meeting: t('notes_cat_meeting'),
      checklist: t('notes_cat_checklist'),
      plan: t('notes_cat_plan'),
      reference: t('notes_cat_reference'),
      journal: t('notes_cat_journal'),
    }
    return map[cat] || cat
  }

  const upsertLocal = (saved: QuickNote) => {
    const next = [saved, ...notes.filter((n) => n.id !== saved.id)].sort((a, b) => {
      if (a.pinned !== b.pinned) return a.pinned ? -1 : 1
      return new Date(b.updated_at).getTime() - new Date(a.updated_at).getTime()
    })
    onNotesChange(next)
  }

  const handleCreate = async () => {
    const raw = bodyInput.trim()
    if (!raw || creating) return
    setCreating(true)
    setErrorMsg(null)
    try {
      const created = await api.createNote({
        raw_content: raw,
        title: titleInput.trim() || undefined,
        enhance_with_ai: enhanceWithAi,
        accent_color: pickedAccent || undefined,
      })
      upsertLocal(created)
      setTitleInput('')
      setBodyInput('')
      setPickedAccent(null)
      setSelectedId(created.id)
      setEditing(false)
      setShowRaw(false)
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : 'Failed to save note')
    } finally {
      setCreating(false)
    }
  }

  const handleTogglePin = async (note: QuickNote) => {
    setBusyId(note.id)
    try {
      const updated = await api.updateNote(note.id, { pinned: !note.pinned })
      upsertLocal(updated)
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : 'Could not update note')
    } finally {
      setBusyId(null)
    }
  }

  const handleToggleChecklist = async (note: QuickNote, itemId: string) => {
    const currentList = note.checklist ?? []
    // Optimistic toggle for crisp instant feel
    const optimistic: QuickNote = {
      ...note,
      checklist: currentList.map((item) =>
        item.id === itemId ? { ...item, done: !item.done } : item,
      ),
    }
    upsertLocal(optimistic)
    try {
      const updated = await api.updateNote(note.id, { toggle_checklist_id: itemId })
      upsertLocal(updated)
    } catch {
      upsertLocal(note)
    }
  }

  const handleRepolish = async (note: QuickNote) => {
    setBusyId(note.id)
    setErrorMsg(null)
    try {
      const updated = await api.updateNote(note.id, { re_render: true })
      upsertLocal(updated)
      setShowRaw(false)
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : 'AI re-polish failed')
    } finally {
      setBusyId(null)
    }
  }

  const handleSaveEdit = async (reRenderWithAi: boolean) => {
    if (!selectedNote || !editRaw.trim()) return
    setBusyId(selectedNote.id)
    setErrorMsg(null)
    try {
      const updated = await api.updateNote(selectedNote.id, {
        title: editTitle.trim() || selectedNote.title,
        raw_content: editRaw.trim(),
        re_render: reRenderWithAi,
      })
      upsertLocal(updated)
      setEditing(false)
      setShowRaw(false)
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : 'Failed to update note')
    } finally {
      setBusyId(null)
    }
  }

  const handleDelete = async (noteId: string) => {
    setBusyId(noteId)
    try {
      await api.deleteNote(noteId)
      onNotesChange(notes.filter((n) => n.id !== noteId))
      if (selectedId === noteId) {
        setSelectedId(null)
        setEditing(false)
      }
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : 'Failed to delete note')
    } finally {
      setBusyId(null)
    }
  }

  const handleCopy = async (note: QuickNote) => {
    const items = note.checklist ?? []
    const checklistText = items.length
      ? '\n\n' + items.map((c) => `- [${c.done ? 'x' : ' '}] ${c.text}`).join('\n')
      : ''
    const payload = `# ${note.title}\n\n${note.rendered_markdown}${checklistText}`
    try {
      await navigator.clipboard.writeText(payload)
      setCopiedId(note.id)
      setTimeout(() => setCopiedId((cur) => (cur === note.id ? null : cur)), 2000)
    } catch {
      // ignore clipboard errors
    }
  }

  const filteredNotes = useMemo(() => {
    const q = query.trim().toLowerCase()
    return notes.filter((n) => {
      if (filter === 'pinned' && !n.pinned) return false
      if (filter !== 'all' && filter !== 'pinned' && (n.category ?? 'note') !== filter) return false
      if (!q) return true
      return (
        n.title.toLowerCase().includes(q) ||
        (n.summary ?? '').toLowerCase().includes(q) ||
        n.rendered_markdown.toLowerCase().includes(q) ||
        n.raw_content.toLowerCase().includes(q) ||
        (n.tags ?? []).some((tag) => tag.toLowerCase().includes(q))
      )
    })
  }, [notes, query, filter])

  const formatDate = (iso: string) => {
    try {
      return new Date(iso).toLocaleDateString(lang === 'ka' ? 'ka-GE' : undefined, {
        month: 'short',
        day: 'numeric',
        hour: '2-digit',
        minute: '2-digit',
      })
    } catch {
      return ''
    }
  }

  // ---------- Full Rendered Note Reader / Editor View ----------
  if (selectedNote) {
    const accent = ACCENT_STYLES[selectedNote.accent_color ?? 'amber'] || ACCENT_STYLES.amber
    const isBusy = busyId === selectedNote.id
    const selectedChecklist = selectedNote.checklist ?? []
    const selectedTags = selectedNote.tags ?? []
    const doneCount = selectedChecklist.filter((c) => c.done).length
    const totalCount = selectedChecklist.length

    return (
      <div className="min-w-0 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <button
            type="button"
            onClick={() => {
              setSelectedId(null)
              setEditing(false)
              setShowRaw(false)
            }}
            className="inline-flex items-center gap-1.5 rounded-full border border-white/[0.08] bg-white/[0.03] px-3 py-1.5 text-xs font-medium text-zinc-300 transition hover:border-white/20 hover:text-white"
          >
            <ArrowLeft className="h-3.5 w-3.5" />
            <span>{t('notes_all_notes')}</span>
          </button>

          <div className="flex flex-wrap items-center gap-1.5">
            <button
              type="button"
              onClick={() => {
                const prompt = `${selectedNote.title}\n\n${selectedNote.raw_content}`
                onSendToAgent(prompt)
              }}
              className="inline-flex items-center gap-1.5 rounded-full border border-amber-300/35 bg-amber-300/12 px-3 py-1.5 text-xs font-medium text-amber-100 transition hover:bg-amber-300/20"
            >
              <Sparkles className="h-3.5 w-3.5 text-amber-300" />
              <span>{t('notes_send_to_agent')}</span>
            </button>

            <button
              type="button"
              disabled={isBusy}
              onClick={() => void handleRepolish(selectedNote)}
              className="inline-flex items-center gap-1.5 rounded-full border border-white/[0.09] bg-white/[0.03] px-3 py-1.5 text-xs font-medium text-zinc-300 transition hover:border-emerald-400/35 hover:text-emerald-200 disabled:opacity-50"
            >
              {isBusy ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
              ) : (
                <Wand2 className="h-3.5 w-3.5 text-emerald-300" />
              )}
              <span className="hidden sm:inline">{t('notes_re_polish')}</span>
            </button>

            <SpeakButton
              text={`${selectedNote.title}. ${selectedNote.summary || ''} ${selectedNote.raw_content}`}
              compact
            />

            <button
              type="button"
              disabled={isBusy}
              onClick={() => void handleShareNote(selectedNote)}
              className="inline-flex items-center gap-1.5 rounded-full border border-white/[0.09] bg-white/[0.03] px-2.5 py-1.5 text-xs text-zinc-300 transition hover:border-amber-300/40 hover:text-amber-100 disabled:opacity-50"
            >
              {sharedNoteId === selectedNote.id ? (
                <Check className="h-3.5 w-3.5 text-emerald-400" />
              ) : (
                <Share2 className="h-3.5 w-3.5 text-amber-300" />
              )}
              <span className="hidden sm:inline">
                {sharedNoteId === selectedNote.id ? t('share_copied') : t('share_btn')}
              </span>
            </button>

            <button
              type="button"
              onClick={() => void handleCopy(selectedNote)}
              className="inline-flex items-center gap-1.5 rounded-full border border-white/[0.09] bg-white/[0.03] px-2.5 py-1.5 text-xs text-zinc-300 transition hover:border-white/20 hover:text-white"
            >
              {copiedId === selectedNote.id ? (
                <Check className="h-3.5 w-3.5 text-emerald-400" />
              ) : (
                <Copy className="h-3.5 w-3.5" />
              )}
              <span className="hidden sm:inline">
                {copiedId === selectedNote.id ? t('notes_copied') : t('notes_copy')}
              </span>
            </button>

            <button
              type="button"
              disabled={isBusy}
              onClick={() => void handleTogglePin(selectedNote)}
              title={selectedNote.pinned ? t('notes_unpin') : t('notes_pin')}
              className={`rounded-full border p-1.5 transition ${
                selectedNote.pinned
                  ? 'border-amber-300/40 bg-amber-300/15 text-amber-200'
                  : 'border-white/[0.09] bg-white/[0.03] text-zinc-400 hover:text-white'
              }`}
            >
              {selectedNote.pinned ? (
                <PinOff className="h-3.5 w-3.5" />
              ) : (
                <Pin className="h-3.5 w-3.5" />
              )}
            </button>

            <button
              type="button"
              onClick={() => {
                if (editing) {
                  setEditing(false)
                } else {
                  setEditTitle(selectedNote.title)
                  setEditRaw(selectedNote.raw_content)
                  setEditing(true)
                }
              }}
              title={t('notes_edit_raw')}
              className={`rounded-full border p-1.5 transition ${
                editing
                  ? 'border-amber-300/40 bg-amber-300/15 text-amber-200'
                  : 'border-white/[0.09] bg-white/[0.03] text-zinc-400 hover:text-white'
              }`}
            >
              <Edit3 className="h-3.5 w-3.5" />
            </button>

            <button
              type="button"
              disabled={isBusy}
              onClick={() => void handleDelete(selectedNote.id)}
              title={t('notes_delete')}
              className="rounded-full border border-white/[0.09] bg-white/[0.03] p-1.5 text-zinc-400 transition hover:border-rose-400/40 hover:bg-rose-500/10 hover:text-rose-300"
            >
              <Trash2 className="h-3.5 w-3.5" />
            </button>
          </div>
        </div>

        {errorMsg && (
          <div className="flex items-center justify-between rounded-xl border border-rose-400/30 bg-rose-500/10 px-3.5 py-2.5 text-xs text-rose-200">
            <span>{errorMsg}</span>
            <button type="button" onClick={() => setErrorMsg(null)}>
              <X className="h-3.5 w-3.5" />
            </button>
          </div>
        )}

        <article className="relative overflow-hidden rounded-2xl border border-white/[0.09] bg-[#12151D]">
          {/* Subtle top editorial accent bar */}
          <div className={`h-[3px] w-full bg-gradient-to-r ${accent.bar}`} />

          <div className="p-5 sm:p-7">
            {/* Meta Badges */}
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex flex-wrap items-center gap-2">
                <span
                  className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 font-mono text-[10px] uppercase tracking-wider ${accent.badge}`}
                >
                  <span className={`h-1.5 w-1.5 rounded-full ${accent.dot}`} />
                  {categoryLabel(selectedNote.category ?? 'note')}
                </span>
                {selectedNote.ai_polished && (
                  <span className="inline-flex items-center gap-1 rounded-full border border-emerald-400/20 bg-emerald-400/[0.08] px-2 py-0.5 font-mono text-[10px] text-emerald-300">
                    <Sparkles className="h-2.5 w-2.5" />
                    {t('notes_ai_badge')}
                  </span>
                )}
                {selectedTags.map((tag) => (
                  <span
                    key={tag}
                    className="rounded-full border border-white/[0.08] bg-white/[0.03] px-2 py-0.5 font-mono text-[10px] text-zinc-400"
                  >
                    #{tag}
                  </span>
                ))}
              </div>
              <span className="font-mono text-[10px] text-zinc-500">
                {formatDate(selectedNote.updated_at)}
              </span>
            </div>

            {editing ? (
              <div className="mt-5 space-y-3.5">
                <input
                  type="text"
                  value={editTitle}
                  onChange={(e) => setEditTitle(e.target.value)}
                  placeholder={t('notes_title_ph')}
                  className="w-full rounded-xl border border-white/[0.1] bg-[#0B0C0F] px-3.5 py-2.5 text-base font-medium text-[#F4F2EC] outline-none focus:border-amber-300/50"
                />
                <textarea
                  rows={8}
                  value={editRaw}
                  onChange={(e) => setEditRaw(e.target.value)}
                  className="w-full resize-y rounded-xl border border-white/[0.1] bg-[#0B0C0F] p-3.5 text-sm leading-relaxed text-zinc-200 outline-none focus:border-amber-300/50"
                />
                <div className="flex flex-wrap items-center justify-end gap-2">
                  <button
                    type="button"
                    onClick={() => setEditing(false)}
                    className="rounded-xl border border-white/[0.09] px-3.5 py-2 text-xs text-zinc-400 transition hover:text-white"
                  >
                    {t('notes_cancel_edit')}
                  </button>
                  <button
                    type="button"
                    disabled={isBusy}
                    onClick={() => void handleSaveEdit(false)}
                    className="rounded-xl border border-white/[0.12] bg-white/[0.06] px-3.5 py-2 text-xs font-medium text-zinc-100 transition hover:bg-white/[0.12] disabled:opacity-50"
                  >
                    {t('notes_save_changes')}
                  </button>
                  <button
                    type="button"
                    disabled={isBusy}
                    onClick={() => void handleSaveEdit(true)}
                    className="inline-flex items-center gap-1.5 rounded-xl bg-amber-300 px-4 py-2 text-xs font-semibold text-[#0B0C0F] transition hover:bg-amber-200 disabled:opacity-50"
                  >
                    {isBusy ? (
                      <Loader2 className="h-3.5 w-3.5 animate-spin" />
                    ) : (
                      <Wand2 className="h-3.5 w-3.5" />
                    )}
                    <span>{t('notes_save_repolish')}</span>
                  </button>
                </div>
              </div>
            ) : (
              <>
                <h2
                  className="mt-4 break-words text-2xl tracking-tight text-[#F4F2EC] sm:text-3xl"
                  style={{ fontFamily: 'var(--font-serif)' }}
                >
                  {selectedNote.title}
                </h2>

                {selectedNote.summary && (
                  <p className="mt-2 break-words text-sm leading-relaxed text-zinc-400">
                    {selectedNote.summary}
                  </p>
                )}

                <div className="my-5 h-[1px] w-full bg-white/[0.07]" />

                {showRaw ? (
                  <pre className="whitespace-pre-wrap break-words rounded-xl border border-white/[0.07] bg-[#0B0C0F]/80 p-4 font-mono text-xs leading-relaxed text-zinc-300">
                    {selectedNote.raw_content}
                  </pre>
                ) : (
                  <NoteMarkdown content={selectedNote.rendered_markdown} />
                )}

                {/* Interactive Action Checklist */}
                {totalCount > 0 && (
                  <div className="mt-6 rounded-xl border border-white/[0.08] bg-[#0B0C0F]/75 p-4">
                    <div className="mb-3 flex items-center justify-between gap-2">
                      <span className="font-mono text-[11px] uppercase tracking-wider text-emerald-300/90">
                        {t('notes_action_checklist')}
                      </span>
                      <span className="font-mono text-[11px] text-zinc-400">
                        {doneCount}/{totalCount}
                      </span>
                    </div>
                    <div className="mb-3.5 h-1 w-full overflow-hidden rounded-full bg-white/[0.07]">
                      <div
                        className="h-full rounded-full bg-emerald-400 transition-all duration-300"
                        style={{ width: `${Math.round((doneCount / totalCount) * 100)}%` }}
                      />
                    </div>
                    <ul className="space-y-2">
                      {selectedChecklist.map((item) => (
                        <li key={item.id}>
                          <button
                            type="button"
                            onClick={() => void handleToggleChecklist(selectedNote, item.id)}
                            className="flex w-full items-start gap-2.5 rounded-lg px-1.5 py-1 text-left transition hover:bg-white/[0.04]"
                          >
                            {item.done ? (
                              <CheckSquare className="mt-0.5 h-4 w-4 shrink-0 text-emerald-400" />
                            ) : (
                              <Square className="mt-0.5 h-4 w-4 shrink-0 text-zinc-500" />
                            )}
                            <span
                              className={`min-w-0 flex-1 break-words text-sm leading-snug ${
                                item.done ? 'text-zinc-500 line-through' : 'text-zinc-200'
                              }`}
                            >
                              {item.text}
                            </span>
                          </button>
                        </li>
                      ))}
                    </ul>
                  </div>
                )}

                {/* Toggle Original vs Rendered */}
                {selectedNote.raw_content.trim() !== selectedNote.rendered_markdown.trim() && (
                  <div className="mt-5 flex justify-end">
                    <button
                      type="button"
                      onClick={() => setShowRaw((v) => !v)}
                      className="inline-flex items-center gap-1.5 text-[11px] text-zinc-500 transition hover:text-zinc-300"
                    >
                      <FileText className="h-3 w-3" />
                      <span>{showRaw ? t('notes_rendered_toggle') : t('notes_raw_toggle')}</span>
                    </button>
                  </div>
                )}
              </>
            )}
          </div>
        </article>
      </div>
    )
  }

  // ---------- Main Quick Notes Workspace (Capture + Cards Grid) ----------
  const filterTabs: { id: FilterMode; label: string }[] = [
    { id: 'all', label: t('notes_filter_all') },
    { id: 'pinned', label: t('notes_filter_pinned') },
    { id: 'idea', label: t('notes_cat_idea') },
    { id: 'checklist', label: t('notes_cat_checklist') },
    { id: 'meeting', label: t('notes_cat_meeting') },
    { id: 'plan', label: t('notes_cat_plan') },
    { id: 'reference', label: t('notes_cat_reference') },
  ]

  return (
    <div className="min-w-0 space-y-5">
      {/* Header Row */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="min-w-0">
          <div className="flex items-center gap-2">
            <StickyNote className="h-4 w-4 text-amber-300" />
            <h2
              className="text-2xl tracking-tight text-[#F4F2EC]"
              style={{ fontFamily: 'var(--font-serif)' }}
            >
              {t('notes_title')}
            </h2>
            <span className="rounded-full border border-white/[0.09] bg-white/[0.04] px-2 py-0.5 font-mono text-[10px] text-zinc-400">
              {notes.length}
            </span>
          </div>
          <p className="mt-0.5 text-xs text-zinc-400">{t('notes_subtitle')}</p>
        </div>

        <button
          type="button"
          onClick={onBack}
          className="inline-flex items-center gap-1.5 rounded-full border border-white/[0.09] bg-white/[0.03] px-3 py-1.5 text-xs font-medium text-zinc-300 transition hover:border-white/20 hover:text-white"
        >
          <ArrowLeft className="h-3.5 w-3.5" />
          <span>{t('notes_back_stage')}</span>
        </button>
      </div>

      {/* Quick Capture Composer */}
      <div className="rounded-2xl border border-white/[0.1] bg-[#12151D] p-4 shadow-lg shadow-black/20 sm:p-5">
        <div className="flex items-center gap-2">
          <input
            type="text"
            value={titleInput}
            onChange={(e) => setTitleInput(e.target.value)}
            placeholder={t('notes_title_ph')}
            className="min-w-0 flex-1 bg-transparent text-sm font-medium text-[#F4F2EC] placeholder-zinc-500 outline-none"
          />
          {/* Optional accent color dots */}
          <div className="hidden items-center gap-1.5 sm:flex">
            {ACCENT_OPTIONS.map((acc) => (
              <button
                key={acc}
                type="button"
                onClick={() => setPickedAccent((cur) => (cur === acc ? null : acc))}
                aria-label={acc}
                className={`h-3.5 w-3.5 rounded-full transition ${ACCENT_STYLES[acc].dot} ${
                  pickedAccent === acc
                    ? 'scale-110 ring-2 ring-white/80 ring-offset-2 ring-offset-[#12151D]'
                    : 'opacity-45 hover:opacity-85'
                }`}
              />
            ))}
          </div>
        </div>

        <textarea
          rows={3}
          value={bodyInput}
          onChange={(e) => setBodyInput(e.target.value)}
          onKeyDown={(e) => {
            if ((e.metaKey || e.ctrlKey) && e.key === 'Enter') {
              e.preventDefault()
              void handleCreate()
            }
          }}
          placeholder={t('notes_body_ph')}
          className="mt-2.5 w-full resize-y rounded-xl border border-white/[0.07] bg-[#0B0C0F]/80 p-3 text-sm leading-relaxed text-[#F4F2EC] placeholder-zinc-500 outline-none transition focus:border-amber-300/45"
        />

        {errorMsg && (
          <div className="mt-2.5 flex items-center justify-between rounded-lg border border-rose-400/30 bg-rose-500/10 px-3 py-2 text-xs text-rose-200">
            <span>{errorMsg}</span>
            <button type="button" onClick={() => setErrorMsg(null)}>
              <X className="h-3.5 w-3.5" />
            </button>
          </div>
        )}

        <div className="mt-3 flex flex-wrap items-center justify-between gap-2.5">
          <div className="flex flex-wrap items-center gap-2">
            {/* Voice Dictation right inside Quick Notes! */}
            <VoiceRecorderButton
              variant="pill"
              onTranscript={(spoken) => {
                setBodyInput((prev) => (prev.trim() ? `${prev.trim()}\n${spoken}` : spoken))
              }}
              onError={(msg) => setErrorMsg(msg)}
            />

            {/* AI Polish vs Plain Toggle */}
            <div className="inline-flex items-center rounded-full border border-white/[0.08] bg-[#0B0C0F] p-0.5 text-[11px]">
              <button
                type="button"
                onClick={() => setEnhanceWithAi(true)}
                className={`inline-flex items-center gap-1 rounded-full px-2.5 py-1 font-medium transition ${
                  enhanceWithAi
                    ? 'bg-amber-300/15 text-amber-200'
                    : 'text-zinc-500 hover:text-zinc-300'
                }`}
              >
                <Wand2 className="h-3 w-3" />
                <span>{t('notes_ai_polish')}</span>
              </button>
              <button
                type="button"
                onClick={() => setEnhanceWithAi(false)}
                className={`rounded-full px-2.5 py-1 font-medium transition ${
                  !enhanceWithAi
                    ? 'bg-white/[0.09] text-zinc-100'
                    : 'text-zinc-500 hover:text-zinc-300'
                }`}
              >
                {t('notes_plain')}
              </button>
            </div>
          </div>

          <button
            type="button"
            disabled={!bodyInput.trim() || creating}
            onClick={() => void handleCreate()}
            className="inline-flex items-center gap-1.5 rounded-xl bg-amber-300 px-4 py-2 text-xs font-semibold text-[#0B0C0F] transition hover:bg-amber-200 disabled:cursor-not-allowed disabled:opacity-45"
          >
            {creating ? (
              <>
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
                <span>{t('notes_saving')}</span>
              </>
            ) : (
              <>
                <Sparkles className="h-3.5 w-3.5" />
                <span>{t('notes_save_render')}</span>
              </>
            )}
          </button>
        </div>
      </div>

      {/* Search & Category Filter Bar */}
      {notes.length > 0 && (
        <div className="space-y-2.5">
          <div className="relative">
            <Search className="pointer-events-none absolute top-1/2 left-3.5 h-3.5 w-3.5 -translate-y-1/2 text-zinc-500" />
            <input
              type="text"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder={t('notes_search_ph')}
              className="w-full rounded-xl border border-white/[0.08] bg-[#101218] py-2 pr-9 pl-9 text-xs text-[#F4F2EC] placeholder-zinc-500 outline-none focus:border-amber-300/40"
            />
            {query && (
              <button
                type="button"
                onClick={() => setQuery('')}
                className="absolute top-1/2 right-3 -translate-y-1/2 text-zinc-500 hover:text-zinc-200"
              >
                <X className="h-3.5 w-3.5" />
              </button>
            )}
          </div>

          <div className="flex items-center gap-1.5 overflow-x-auto pb-1">
            {filterTabs.map((ft) => {
              const active = filter === ft.id
              return (
                <button
                  key={ft.id}
                  type="button"
                  onClick={() => setFilter(ft.id)}
                  className={`shrink-0 rounded-full border px-3 py-1 text-[11px] font-medium transition ${
                    active
                      ? 'border-amber-300/40 bg-amber-300/15 text-amber-100'
                      : 'border-white/[0.07] bg-white/[0.02] text-zinc-400 hover:border-white/15 hover:text-zinc-200'
                  }`}
                >
                  {ft.label}
                </button>
              )
            })}
          </div>
        </div>
      )}

      {/* Notes Grid */}
      {filteredNotes.length === 0 ? (
        <div className="rounded-2xl border border-dashed border-white/[0.09] bg-[#101218]/60 p-8 text-center">
          <div className="mx-auto flex h-10 w-10 items-center justify-center rounded-full border border-amber-300/20 bg-amber-300/10 text-amber-200">
            <StickyNote className="h-5 w-5" />
          </div>
          <h3
            className="mt-3.5 text-xl text-[#F4F2EC]"
            style={{ fontFamily: 'var(--font-serif)' }}
          >
            {t('notes_empty_title')}
          </h3>
          <p className="mx-auto mt-1.5 max-w-md text-xs leading-relaxed text-zinc-400">
            {t('notes_empty_body')}
          </p>
        </div>
      ) : (
        <div className="grid grid-cols-1 gap-3.5 sm:grid-cols-2">
          {filteredNotes.map((note) => {
            const accent = ACCENT_STYLES[note.accent_color ?? 'amber'] || ACCENT_STYLES.amber
            const noteChecklist = note.checklist ?? []
            const noteTags = note.tags ?? []
            const doneCount = noteChecklist.filter((c) => c.done).length
            return (
              <div
                key={note.id}
                className={`group relative flex min-w-0 flex-col overflow-hidden rounded-2xl border border-white/[0.08] bg-[#12151D] transition ${accent.border}`}
              >
                <div className={`h-[2.5px] w-full bg-gradient-to-r ${accent.bar}`} />

                <div className="flex flex-1 flex-col p-4">
                  {/* Top Meta */}
                  <div className="flex items-center justify-between gap-2">
                    <div className="flex min-w-0 items-center gap-1.5">
                      <span
                        className={`inline-flex shrink-0 items-center gap-1 rounded-full border px-2 py-0.5 font-mono text-[9px] uppercase tracking-wider ${accent.badge}`}
                      >
                        <span className={`h-1.5 w-1.5 rounded-full ${accent.dot}`} />
                        {categoryLabel(note.category ?? 'note')}
                      </span>
                      {note.ai_polished && (
                        <Sparkles className="h-3 w-3 shrink-0 text-emerald-300/80" />
                      )}
                    </div>

                    <div className="flex shrink-0 items-center gap-1">
                      <button
                        type="button"
                        onClick={() => void handleTogglePin(note)}
                        title={note.pinned ? t('notes_unpin') : t('notes_pin')}
                        className={`rounded-md p-1 transition ${
                          note.pinned
                            ? 'text-amber-300'
                            : 'text-zinc-600 opacity-70 hover:text-zinc-200 group-hover:opacity-100'
                        }`}
                      >
                        <Pin className="h-3.5 w-3.5" />
                      </button>
                      <button
                        type="button"
                        onClick={() => void handleDelete(note.id)}
                        title={t('notes_delete')}
                        className="rounded-md p-1 text-zinc-600 opacity-70 transition hover:text-rose-300 group-hover:opacity-100"
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                      </button>
                    </div>
                  </div>

                  {/* Clickable Card Body */}
                  <button
                    type="button"
                    onClick={() => {
                      setSelectedId(note.id)
                      setEditing(false)
                      setShowRaw(false)
                    }}
                    className="mt-2.5 flex-1 text-left"
                  >
                    <h3
                      className="line-clamp-2 break-words text-lg leading-snug text-[#F4F2EC] transition group-hover:text-amber-100"
                      style={{ fontFamily: 'var(--font-serif)' }}
                    >
                      {note.title}
                    </h3>

                    {note.summary && (
                      <p className="mt-1 line-clamp-2 break-words text-xs text-zinc-400">
                        {note.summary}
                      </p>
                    )}

                    <div className="mt-2.5 max-h-28 overflow-hidden [mask-image:linear-gradient(to_bottom,black_65%,transparent_100%)]">
                      <NoteMarkdown content={note.rendered_markdown} compact />
                    </div>
                  </button>

                  {/* Inline Quick Checklist Preview (up to 3 items, directly checkable!) */}
                  {noteChecklist.length > 0 && (
                    <div className="mt-3 space-y-1 border-t border-white/[0.06] pt-2.5">
                      {noteChecklist.slice(0, 3).map((item) => (
                        <button
                          key={item.id}
                          type="button"
                          onClick={() => void handleToggleChecklist(note, item.id)}
                          className="flex w-full items-start gap-2 rounded px-1 py-0.5 text-left text-[11px] transition hover:bg-white/[0.04]"
                        >
                          {item.done ? (
                            <CheckSquare className="mt-0.5 h-3.5 w-3.5 shrink-0 text-emerald-400" />
                          ) : (
                            <Square className="mt-0.5 h-3.5 w-3.5 shrink-0 text-zinc-500" />
                          )}
                          <span
                            className={`line-clamp-1 min-w-0 flex-1 ${
                              item.done ? 'text-zinc-500 line-through' : 'text-zinc-300'
                            }`}
                          >
                            {item.text}
                          </span>
                        </button>
                      ))}
                      {noteChecklist.length > 3 && (
                        <p className="pl-1 font-mono text-[10px] text-zinc-500">
                          +{noteChecklist.length - 3} more ({doneCount}/{noteChecklist.length})
                        </p>
                      )}
                    </div>
                  )}

                  {/* Footer Tags & Timestamp */}
                  <div className="mt-3 flex flex-wrap items-center justify-between gap-2 border-t border-white/[0.06] pt-2.5">
                    <div className="flex flex-wrap items-center gap-1">
                      {noteTags.slice(0, 3).map((tag) => (
                        <span
                          key={tag}
                          className="rounded-full bg-white/[0.04] px-2 py-0.5 font-mono text-[9px] text-zinc-400"
                        >
                          #{tag}
                        </span>
                      ))}
                    </div>
                    <span className="font-mono text-[10px] text-zinc-500">
                      {formatDate(note.updated_at)}
                    </span>
                  </div>
                </div>
              </div>
            )
          })}
        </div>
      )}
    </div>
  )
}
