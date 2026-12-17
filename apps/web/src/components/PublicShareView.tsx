import { useEffect, useState } from 'react'
import { ArrowUpRight, CheckCircle2, Eye, Loader2, Sparkles, StickyNote } from 'lucide-react'
import { api, type PublicShareResponse } from '../api/client'
import { LanguageToggle, useI18n } from '../i18n/LanguageContext'
import { ActionButtonBar } from './ActionButtonBar'
import { NoteMarkdown } from './NoteMarkdown'

interface PublicShareViewProps {
  slug: string
}

export function PublicShareView({ slug }: PublicShareViewProps) {
  const { t } = useI18n()
  const [data, setData] = useState<PublicShareResponse | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [loading, setLoading] = useState(true)

  useEffect(() => {
    api
      .getPublicShare(slug)
      .then((res) => setData(res))
      .catch((err) => setError(err instanceof Error ? err.message : 'Shared link not found'))
      .finally(() => setLoading(false))
  }, [slug])

  return (
    <div className="min-h-dvh bg-[#0B0C0F] px-4 py-6 text-[#F4F2EC] sm:px-8 sm:py-10">
      <div className="mx-auto max-w-3xl">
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
            <a
              href="/"
              className="inline-flex items-center gap-1.5 rounded-full bg-amber-300 px-3.5 py-1.5 text-xs font-semibold text-[#0B0C0F] transition hover:bg-amber-200"
            >
              <Sparkles className="h-3.5 w-3.5" />
              <span>Try do.</span>
            </a>
          </div>
        </header>

        {loading ? (
          <div className="flex items-center justify-center rounded-2xl border border-white/[0.08] bg-[#12151D] py-20 text-xs text-zinc-400">
            <Loader2 className="mr-2 h-4 w-4 animate-spin text-amber-300" />
            Loading shared page…
          </div>
        ) : error || !data ? (
          <div className="rounded-2xl border border-white/[0.08] bg-[#12151D] p-8 text-center">
            <p className="text-sm text-zinc-300">{error || 'This link could not be found.'}</p>
            <a
              href="/"
              className="mt-4 inline-flex items-center gap-1.5 rounded-xl bg-amber-300 px-4 py-2 text-xs font-semibold text-[#0B0C0F]"
            >
              <span>Open do.</span>
              <ArrowUpRight className="h-3.5 w-3.5" />
            </a>
          </div>
        ) : (
          <article className="overflow-hidden rounded-2xl border border-white/[0.1] bg-[#12151D] shadow-2xl">
            <div className="h-[3px] w-full bg-gradient-to-r from-amber-300 via-emerald-400/70 to-transparent" />
            <div className="p-6 sm:p-8">
              <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
                <div className="flex items-center gap-2">
                  <span className="inline-flex items-center gap-1.5 rounded-full border border-amber-300/25 bg-amber-300/10 px-2.5 py-0.5 font-mono text-[10px] uppercase tracking-wider text-amber-200">
                    {data.kind === 'note' ? (
                      <StickyNote className="h-3 w-3" />
                    ) : (
                      <CheckCircle2 className="h-3 w-3 text-emerald-300" />
                    )}
                    {t('share_public_badge')} · {data.creator_name}
                  </span>
                </div>
                <span className="inline-flex items-center gap-1 font-mono text-[10px] text-zinc-500">
                  <Eye className="h-3 w-3" />
                  {data.views}
                </span>
              </div>

              <h1
                className="mt-4 text-3xl tracking-tight text-[#F4F2EC] sm:text-4xl"
                style={{ fontFamily: 'var(--font-serif)' }}
              >
                {data.title}
              </h1>

              {data.subtitle && (
                <p className="mt-2 text-sm leading-relaxed text-zinc-400">{data.subtitle}</p>
              )}

              <div className="my-6 h-[1px] bg-white/[0.08]" />

              {data.kind === 'note' && data.note && (
                <div className="space-y-6">
                  <NoteMarkdown content={data.note.rendered_markdown} />
                  {(data.note.checklist ?? []).length > 0 && (
                    <div className="rounded-xl border border-white/[0.08] bg-[#0B0C0F]/75 p-4">
                      <p className="mb-2.5 font-mono text-[10px] uppercase tracking-wider text-emerald-300">
                        {t('notes_action_checklist')}
                      </p>
                      <ul className="space-y-1.5 text-sm">
                        {(data.note.checklist ?? []).map((item) => (
                          <li key={item.id} className="flex items-start gap-2">
                            <span className={item.done ? 'text-emerald-400' : 'text-zinc-500'}>
                              {item.done ? '✓' : '○'}
                            </span>
                            <span className={item.done ? 'text-zinc-500 line-through' : 'text-zinc-200'}>
                              {item.text}
                            </span>
                          </li>
                        ))}
                      </ul>
                    </div>
                  )}
                </div>
              )}

              {data.kind === 'dossier' && data.dossier && (
                <div className="space-y-6">
                  {(data.dossier.actions ?? []).length > 0 && (
                    <ActionButtonBar actions={data.dossier.actions ?? []} />
                  )}

                  {(data.dossier.highlights ?? []).length > 0 && (
                    <ul className="space-y-2 text-sm text-zinc-200">
                      {(data.dossier.highlights ?? []).map((d, idx) => (
                        <li key={idx} className="flex items-start gap-2.5">
                          <span className="mt-2 h-1.5 w-1.5 shrink-0 rounded-full bg-emerald-400" />
                          <span>{d}</span>
                        </li>
                      ))}
                    </ul>
                  )}

                  {(data.dossier.sections ?? []).map((sec, idx) => (
                    <div
                      key={idx}
                      className="rounded-xl border border-white/[0.08] bg-[#0B0C0F]/70 p-4"
                    >
                      <h3 className="font-mono text-xs uppercase tracking-wider text-amber-200">
                        {sec.heading}
                      </h3>
                      <ul className="mt-2.5 space-y-1.5 text-sm text-zinc-300">
                        {(sec.items ?? []).map((it, i) => (
                          <li key={i} className="flex items-start gap-2">
                            <span className="mt-2 h-1 w-1 shrink-0 rounded-full bg-amber-300/70" />
                            <span>{it}</span>
                          </li>
                        ))}
                      </ul>
                    </div>
                  ))}
                </div>
              )}

              <div className="mt-8 flex flex-wrap items-center justify-between gap-3 rounded-xl border border-amber-300/20 bg-amber-300/[0.05] px-4 py-3.5">
                <p className="text-xs text-zinc-300">
                  Curated autonomously with <strong className="text-white">do.</strong> — Agentic-as-a-Service.
                </p>
                <a
                  href="/"
                  className="inline-flex items-center gap-1.5 rounded-full bg-amber-300 px-3.5 py-1.5 text-xs font-semibold text-[#0B0C0F] transition hover:bg-amber-200"
                >
                  <span>{t('share_try_cta')}</span>
                </a>
              </div>
            </div>
          </article>
        )}
      </div>
    </div>
  )
}
