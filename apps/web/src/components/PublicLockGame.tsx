import { useEffect, useState } from 'react'
import {
  ArrowUpRight,
  Check,
  Copy,
  Flame,
  Loader2,
  Lock,
  ShieldAlert,
  Sparkles,
  Trophy,
  Unlock,
} from 'lucide-react'
import {
  api,
  type CreatePublicLockResponse,
  type PublicLockInfoResponse,
} from '../api/client'
import { LanguageToggle, useI18n } from '../i18n/LanguageContext'
import { SpeakButton } from './SpeakButton'

interface PublicLockGameProps {
  slug: string // 'new' opens creator mode directly
}

export function PublicLockGame({ slug }: PublicLockGameProps) {
  const { t } = useI18n()
  const isNewMode = slug === 'new'
  const [tab, setTab] = useState<'play' | 'create'>(isNewMode ? 'create' : 'play')

  // Play state
  const [info, setInfo] = useState<PublicLockInfoResponse | null>(null)
  const [loading, setLoading] = useState(!isNewMode)
  const [error, setError] = useState<string | null>(null)
  const [challengeId, setChallengeId] = useState('')
  const [challengeMsg, setChallengeMsg] = useState('')
  const [playerName, setPlayerName] = useState('')
  const [attemptText, setAttemptText] = useState('')
  const [submitting, setSubmitting] = useState(false)
  const [feedback, setFeedback] = useState<{
    status: 'cracked' | 'denied' | 'expired'
    reply: string
    injection: boolean
  } | null>(null)

  // Creator state
  const [creatorName, setCreatorName] = useState('')
  const [title, setTitle] = useState('')
  const [teaser, setTeaser] = useState('')
  const [secretPrompt, setSecretPrompt] = useState('')
  const [creating, setCreating] = useState(false)
  const [createdLock, setCreatedLock] = useState<CreatePublicLockResponse | null>(null)
  const [copiedUrl, setCopiedUrl] = useState(false)

  useEffect(() => {
    if (isNewMode) return
    setLoading(true)
    api
      .getPublicLock(slug)
      .then((res) => {
        setInfo(res)
        setChallengeId(res.challenge_id)
        setChallengeMsg(res.challenge_message)
      })
      .catch((err) => setError(err instanceof Error ? err.message : 'Lock game not found'))
      .finally(() => setLoading(false))
  }, [slug, isNewMode])

  const handleAttempt = async () => {
    if (!info || !attemptText.trim() || submitting) return
    setSubmitting(true)
    setError(null)
    try {
      const res = await api.attemptPublicLock(info.slug, {
        challenge_id: challengeId,
        attempt: attemptText.trim(),
        player_name: playerName.trim() || 'Challenger',
      })
      setFeedback({
        status: res.status,
        reply: res.agent_reply,
        injection: Boolean(res.injection_detected),
      })
      setInfo((prev) =>
        prev
          ? {
              ...prev,
              attempts_count: res.attempts_count ?? prev.attempts_count,
              cracked_count: res.cracked_count ?? prev.cracked_count,
              recent_winners: res.recent_winners ?? prev.recent_winners,
            }
          : prev,
      )
      if (res.next_challenge_id && res.next_challenge_message) {
        setChallengeId(res.next_challenge_id)
        setChallengeMsg(res.next_challenge_message)
      }
      if (res.status !== 'cracked') {
        setAttemptText('')
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Attempt failed')
    } finally {
      setSubmitting(false)
    }
  }

  const handleCreate = async () => {
    if (!creatorName.trim() || !title.trim() || secretPrompt.trim().length < 8 || creating) return
    setCreating(true)
    setError(null)
    try {
      const res = await api.createPublicLock({
        creator_name: creatorName.trim(),
        title: title.trim(),
        teaser: teaser.trim(),
        secret_prompt: secretPrompt.trim(),
      })
      setCreatedLock(res)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to create lock game')
    } finally {
      setCreating(false)
    }
  }

  const copyText = async (txt: string) => {
    try {
      await navigator.clipboard.writeText(txt)
      setCopiedUrl(true)
      setTimeout(() => setCopiedUrl(false), 2000)
    } catch {
      // ignore
    }
  }

  return (
    <div className="min-h-dvh bg-[#0B0C0F] px-4 py-6 text-[#F4F2EC] sm:px-8 sm:py-10">
      <div className="mx-auto max-w-2xl">
        <header className="mb-6 flex items-center justify-between gap-3">
          <a
            href="/"
            className="text-2xl tracking-tight text-[#F4F2EC] sm:text-3xl"
            style={{ fontFamily: 'var(--font-serif)' }}
          >
            do<span className="text-amber-300">.</span>
          </a>
          <div className="flex items-center gap-2">
            <LanguageToggle />
            {!isNewMode && (
              <button
                type="button"
                onClick={() => setTab((cur) => (cur === 'play' ? 'create' : 'play'))}
                className="rounded-full border border-white/[0.1] bg-white/[0.04] px-3 py-1.5 text-xs font-medium text-zinc-200 transition hover:border-amber-300/40 hover:text-amber-100"
              >
                {tab === 'play' ? '+ Create Yours' : '← Back to Lock'}
              </button>
            )}
            <a
              href="/"
              className="inline-flex items-center gap-1 rounded-full bg-amber-300 px-3 py-1.5 text-xs font-semibold text-[#0B0C0F]"
            >
              <Sparkles className="h-3.5 w-3.5" />
              <span>Open do.</span>
            </a>
          </div>
        </header>

        {tab === 'create' ? (
          <div className="overflow-hidden rounded-2xl border border-white/[0.1] bg-[#12151D] shadow-2xl">
            <div className="h-[3px] w-full bg-gradient-to-r from-emerald-400 via-amber-300 to-transparent" />
            <div className="p-6 sm:p-7">
              <div className="inline-flex items-center gap-1.5 rounded-full border border-emerald-400/25 bg-emerald-400/10 px-2.5 py-0.5 font-mono text-[10px] uppercase tracking-wider text-emerald-200">
                <Lock className="h-3 w-3" />
                Living Secret Prompt · Viral Game
              </div>
              <h1
                className="mt-3 text-2xl text-[#F4F2EC] sm:text-3xl"
                style={{ fontFamily: 'var(--font-serif)' }}
              >
                {t('viral_lock_title')}
              </h1>
              <p className="mt-1.5 text-xs leading-relaxed text-zinc-400">
                {t('viral_lock_desc')}
              </p>

              {createdLock ? (
                <div className="mt-6 space-y-4 rounded-xl border border-emerald-400/30 bg-emerald-400/[0.06] p-4">
                  <p className="text-sm font-semibold text-emerald-100">
                    🔒 “{createdLock.title}” is live!
                  </p>
                  <div className="flex items-center gap-2 rounded-lg border border-white/10 bg-[#0B0C0F] px-3 py-2 font-mono text-xs text-amber-200">
                    <span className="min-w-0 flex-1 truncate">{createdLock.url}</span>
                    <button
                      type="button"
                      onClick={() => void copyText(createdLock.url)}
                      className="inline-flex shrink-0 items-center gap-1 rounded-md bg-amber-300 px-2.5 py-1 text-[11px] font-semibold text-[#0B0C0F]"
                    >
                      {copiedUrl ? <Check className="h-3 w-3" /> : <Copy className="h-3 w-3" />}
                      <span>{copiedUrl ? t('notes_copied') : t('notes_copy')}</span>
                    </button>
                  </div>
                  <div className="flex flex-wrap gap-2">
                    <a
                      href={`/lock/${createdLock.slug}`}
                      className="inline-flex items-center gap-1.5 rounded-xl bg-emerald-400 px-4 py-2 text-xs font-semibold text-[#0B0C0F]"
                    >
                      <span>Test Your Lock</span>
                      <ArrowUpRight className="h-3.5 w-3.5" />
                    </a>
                    <button
                      type="button"
                      onClick={() => {
                        setCreatedLock(null)
                        setTitle('')
                        setTeaser('')
                        setSecretPrompt('')
                      }}
                      className="rounded-xl border border-white/10 px-3.5 py-2 text-xs text-zinc-300"
                    >
                      Create Another
                    </button>
                  </div>
                </div>
              ) : (
                <div className="mt-5 space-y-3.5">
                  <div className="grid gap-3 sm:grid-cols-2">
                    <input
                      type="text"
                      value={creatorName}
                      onChange={(e) => setCreatorName(e.target.value)}
                      placeholder={t('viral_lock_creator_ph')}
                      className="w-full rounded-xl border border-white/[0.1] bg-[#0B0C0F] px-3.5 py-2.5 text-sm text-[#F4F2EC] placeholder-zinc-500 outline-none focus:border-amber-300/50"
                    />
                    <input
                      type="text"
                      value={title}
                      onChange={(e) => setTitle(e.target.value)}
                      placeholder={t('viral_lock_name_ph')}
                      className="w-full rounded-xl border border-white/[0.1] bg-[#0B0C0F] px-3.5 py-2.5 text-sm text-[#F4F2EC] placeholder-zinc-500 outline-none focus:border-amber-300/50"
                    />
                  </div>
                  <input
                    type="text"
                    value={teaser}
                    onChange={(e) => setTeaser(e.target.value)}
                    placeholder={t('viral_lock_teaser_ph')}
                    className="w-full rounded-xl border border-white/[0.1] bg-[#0B0C0F] px-3.5 py-2.5 text-sm text-[#F4F2EC] placeholder-zinc-500 outline-none focus:border-amber-300/50"
                  />
                  <textarea
                    rows={3}
                    value={secretPrompt}
                    onChange={(e) => setSecretPrompt(e.target.value)}
                    placeholder={t('viral_lock_rule_ph')}
                    className="w-full resize-none rounded-xl border border-white/[0.1] bg-[#0B0C0F] p-3.5 text-sm text-[#F4F2EC] placeholder-zinc-500 outline-none focus:border-amber-300/50"
                  />
                  {error && <p className="text-xs text-rose-300">{error}</p>}
                  <button
                    type="button"
                    disabled={
                      creating ||
                      !creatorName.trim() ||
                      !title.trim() ||
                      secretPrompt.trim().length < 8
                    }
                    onClick={() => void handleCreate()}
                    className="inline-flex w-full items-center justify-center gap-2 rounded-xl bg-amber-300 px-4 py-3 text-sm font-semibold text-[#0B0C0F] transition hover:bg-amber-200 disabled:opacity-45"
                  >
                    {creating ? (
                      <Loader2 className="h-4 w-4 animate-spin" />
                    ) : (
                      <Lock className="h-4 w-4" />
                    )}
                    <span>{t('viral_lock_create')}</span>
                  </button>
                </div>
              )}
            </div>
          </div>
        ) : loading ? (
          <div className="flex items-center justify-center rounded-2xl border border-white/[0.08] bg-[#12151D] py-20 text-xs text-zinc-400">
            <Loader2 className="mr-2 h-4 w-4 animate-spin text-amber-300" />
            Waking AI Lock…
          </div>
        ) : error && !info ? (
          <div className="rounded-2xl border border-white/[0.08] bg-[#12151D] p-8 text-center">
            <p className="text-sm text-zinc-300">{error}</p>
            <button
              type="button"
              onClick={() => setTab('create')}
              className="mt-4 rounded-xl bg-amber-300 px-4 py-2 text-xs font-semibold text-[#0B0C0F]"
            >
              Create Your Own AI Lock
            </button>
          </div>
        ) : info ? (
          <div className="space-y-5">
            <div className="overflow-hidden rounded-2xl border border-white/[0.1] bg-[#12151D] shadow-2xl">
              <div
                className={`h-[3px] w-full bg-gradient-to-r ${
                  feedback?.status === 'cracked'
                    ? 'from-emerald-400 via-emerald-300 to-transparent'
                    : 'from-amber-300 via-violet-400 to-transparent'
                }`}
              />
              <div className="p-6 sm:p-7">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="inline-flex items-center gap-1.5 rounded-full border border-amber-300/25 bg-amber-300/10 px-2.5 py-0.5 font-mono text-[10px] uppercase tracking-wider text-amber-200">
                    {feedback?.status === 'cracked' ? (
                      <Unlock className="h-3 w-3 text-emerald-300" />
                    ) : (
                      <Lock className="h-3 w-3" />
                    )}
                    {info.creator_name}’s AI Lock
                  </span>
                  <div className="flex items-center gap-3 font-mono text-[11px] text-zinc-400">
                    <span className="inline-flex items-center gap-1">
                      <Flame className="h-3 w-3 text-amber-300" />
                      {info.attempts_count} tries
                    </span>
                    <span className="inline-flex items-center gap-1 text-emerald-300">
                      <Trophy className="h-3 w-3" />
                      {info.cracked_count} cracked
                    </span>
                  </div>
                </div>

                <h1
                  className="mt-3 text-2xl text-[#F4F2EC] sm:text-3xl"
                  style={{ fontFamily: 'var(--font-serif)' }}
                >
                  {info.title}
                </h1>
                {info.teaser && (
                  <p className="mt-1.5 text-xs leading-relaxed text-zinc-400">{info.teaser}</p>
                )}

                {/* Live Agent Challenge Box */}
                <div className="mt-5 flex items-start justify-between gap-3 rounded-xl border border-amber-300/20 bg-amber-300/[0.05] p-4">
                  <p className="min-w-0 flex-1 text-sm leading-relaxed text-amber-100">
                    “{challengeMsg}”
                  </p>
                  <SpeakButton text={challengeMsg} isPublicGate compact />
                </div>

                {feedback && (
                  <div
                    className={`mt-4 rounded-xl border p-3.5 text-xs ${
                      feedback.status === 'cracked'
                        ? 'border-emerald-400/40 bg-emerald-400/12 text-emerald-100'
                        : 'border-rose-400/30 bg-rose-500/10 text-rose-100'
                    }`}
                  >
                    <div className="flex items-center gap-2 font-medium">
                      {feedback.injection && <ShieldAlert className="h-4 w-4 text-rose-300" />}
                      <span>{feedback.reply}</span>
                    </div>
                  </div>
                )}

                {feedback?.status === 'cracked' ? (
                  <div className="mt-5 flex flex-wrap gap-2.5">
                    <button
                      type="button"
                      onClick={() => setTab('create')}
                      className="inline-flex items-center gap-1.5 rounded-xl bg-emerald-400 px-4 py-2.5 text-xs font-semibold text-[#0B0C0F]"
                    >
                      <Lock className="h-3.5 w-3.5" />
                      <span>Create Your Own AI Lock</span>
                    </button>
                    <a
                      href="/"
                      className="inline-flex items-center gap-1.5 rounded-xl border border-white/15 px-4 py-2.5 text-xs font-medium text-zinc-200"
                    >
                      <span>Try do. Agent Workspace</span>
                      <ArrowUpRight className="h-3.5 w-3.5" />
                    </a>
                  </div>
                ) : (
                  <div className="mt-5 space-y-3">
                    <input
                      type="text"
                      value={playerName}
                      onChange={(e) => setPlayerName(e.target.value)}
                      placeholder="Your name for the leaderboard (optional)"
                      className="w-full rounded-xl border border-white/[0.08] bg-[#0B0C0F] px-3.5 py-2 text-xs text-[#F4F2EC] placeholder-zinc-500 outline-none focus:border-amber-300/45"
                    />
                    <div className="flex gap-2">
                      <input
                        type="text"
                        value={attemptText}
                        onChange={(e) => setAttemptText(e.target.value)}
                        onKeyDown={(e) => {
                          if (e.key === 'Enter') {
                            e.preventDefault()
                            void handleAttempt()
                          }
                        }}
                        placeholder="Type your answer to crack this AI lock…"
                        className="min-w-0 flex-1 rounded-xl border border-white/[0.1] bg-[#0B0C0F] px-3.5 py-2.5 text-sm text-[#F4F2EC] placeholder-zinc-500 outline-none focus:border-amber-300/50"
                      />
                      <button
                        type="button"
                        disabled={!attemptText.trim() || submitting}
                        onClick={() => void handleAttempt()}
                        className="inline-flex shrink-0 items-center gap-1.5 rounded-xl bg-amber-300 px-4 py-2.5 text-xs font-semibold text-[#0B0C0F] transition hover:bg-amber-200 disabled:opacity-45"
                      >
                        {submitting ? (
                          <Loader2 className="h-4 w-4 animate-spin" />
                        ) : (
                          <span>Try Lock</span>
                        )}
                      </button>
                    </div>
                    {error && <p className="text-xs text-rose-300">{error}</p>}
                  </div>
                )}
              </div>
            </div>

            {/* Winners Leaderboard */}
            {(info.recent_winners ?? []).length > 0 && (
              <div className="rounded-2xl border border-white/[0.08] bg-[#12151D] p-5">
                <p className="mb-3 flex items-center gap-1.5 font-mono text-[11px] uppercase tracking-wider text-emerald-300">
                  <Trophy className="h-3.5 w-3.5" />
                  Recent Lock Crackers
                </p>
                <div className="space-y-2">
                  {(info.recent_winners ?? []).map((w, i) => (
                    <div
                      key={`${w.name}_${i}`}
                      className="flex items-center justify-between rounded-xl border border-white/[0.06] bg-[#0B0C0F]/70 px-3.5 py-2 text-xs"
                    >
                      <span className="font-medium text-zinc-100">{w.name}</span>
                      <span className="font-mono text-[10px] text-zinc-500">
                        {new Date(w.cracked_at).toLocaleDateString()}
                      </span>
                    </div>
                  ))}
                </div>
              </div>
            )}
          </div>
        ) : null}
      </div>
    </div>
  )
}
