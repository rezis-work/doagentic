import { useState } from 'react'
import {
  CalendarPlus,
  Check,
  Copy,
  ExternalLink,
  Mail,
  MapPin,
  Plane,
  ShoppingBag,
} from 'lucide-react'
import type { ActionButton } from '../api/client'

interface ActionButtonBarProps {
  actions: ActionButton[]
  size?: 'sm' | 'md'
}

function downloadIcs(act: ActionButton) {
  const title = act.calendar_title || act.label
  const startDate = act.calendar_start_iso ? new Date(act.calendar_start_iso) : new Date(Date.now() + 86400000)
  const validStart = Number.isNaN(startDate.getTime()) ? new Date(Date.now() + 86400000) : startDate
  const durationMs = (act.calendar_duration_mins || 60) * 60 * 1000
  const endDate = new Date(validStart.getTime() + durationMs)

  const fmt = (d: Date) =>
    d
      .toISOString()
      .replace(/[-:]/g, '')
      .replace(/\.\d{3}Z$/, 'Z')

  const esc = (s: string) => s.replace(/[\r\n]+/g, '\\n').replace(/,/g, '\\,')
  const ics = [
    'BEGIN:VCALENDAR',
    'VERSION:2.0',
    'PRODID:-//do-agentic//GaaS//EN',
    'BEGIN:VEVENT',
    `DTSTART:${fmt(validStart)}`,
    `DTEND:${fmt(endDate)}`,
    `SUMMARY:${esc(title)}`,
    act.calendar_location ? `LOCATION:${esc(act.calendar_location)}` : '',
    act.calendar_description ? `DESCRIPTION:${esc(act.calendar_description)}` : '',
    'END:VEVENT',
    'END:VCALENDAR',
  ]
    .filter(Boolean)
    .join('\r\n')

  const blob = new Blob([ics], { type: 'text/calendar;charset=utf-8' })
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = `${title.toLowerCase().replace(/[^a-z0-9]+/g, '-').slice(0, 40) || 'event'}.ics`
  a.click()
  URL.revokeObjectURL(url)
}

function buildMailtoHref(act: ActionButton): string {
  const to = encodeURIComponent(act.mailto_to || '')
  const params: string[] = []
  if (act.mailto_subject) params.push(`subject=${encodeURIComponent(act.mailto_subject)}`)
  if (act.mailto_body) params.push(`body=${encodeURIComponent(act.mailto_body)}`)
  return `mailto:${to}${params.length ? '?' + params.join('&') : ''}`
}

export function ActionButtonBar({ actions, size = 'md' }: ActionButtonBarProps) {
  const [copiedId, setCopiedId] = useState<string | null>(null)

  if (!actions || actions.length === 0) return null

  const baseClass =
    size === 'sm'
      ? 'inline-flex max-w-full min-w-0 items-center gap-1.5 rounded-lg border px-2.5 py-1 text-[11px] font-medium transition'
      : 'inline-flex max-w-full min-w-0 items-center gap-1.5 rounded-xl border px-3 py-2 text-xs font-semibold transition sm:px-3.5'

  const styleByKind = (kind: ActionButton['kind']) => {
    switch (kind) {
      case 'shop':
        return 'border-amber-300/35 bg-amber-300/12 text-amber-100 hover:bg-amber-300/20'
      case 'maps':
        return 'border-emerald-400/30 bg-emerald-400/10 text-emerald-200 hover:bg-emerald-400/20'
      case 'flights':
        return 'border-sky-400/30 bg-sky-400/10 text-sky-200 hover:bg-sky-400/20'
      case 'mail':
        return 'border-emerald-400/35 bg-emerald-400/15 text-emerald-100 hover:bg-emerald-400/25'
      case 'calendar':
        return 'border-violet-400/30 bg-violet-400/10 text-violet-200 hover:bg-violet-400/20'
      default:
        return 'border-white/12 bg-white/[0.05] text-[#F4F2EC] hover:border-white/25 hover:bg-white/[0.1]'
    }
  }

  const iconFor = (kind: ActionButton['kind']) => {
    const cls = size === 'sm' ? 'h-3 w-3 shrink-0' : 'h-3.5 w-3.5 shrink-0'
    switch (kind) {
      case 'shop':
        return <ShoppingBag className={cls} />
      case 'maps':
        return <MapPin className={cls} />
      case 'flights':
        return <Plane className={cls} />
      case 'mail':
        return <Mail className={cls} />
      case 'calendar':
        return <CalendarPlus className={cls} />
      case 'copy':
        return <Copy className={cls} />
      default:
        return <ExternalLink className={cls} />
    }
  }

  return (
    <div className="flex flex-wrap items-center gap-2">
      {actions.map((act) => {
        const cls = `${baseClass} ${styleByKind(act.kind)}`
        if (act.kind === 'calendar') {
          return (
            <button key={act.id} type="button" onClick={() => downloadIcs(act)} className={cls}>
              {iconFor(act.kind)}
              <span className="truncate">{act.label}</span>
            </button>
          )
        }
        if (act.kind === 'mail') {
          return (
            <a key={act.id} href={buildMailtoHref(act)} className={cls}>
              {iconFor(act.kind)}
              <span className="truncate">{act.label}</span>
            </a>
          )
        }
        if (act.kind === 'copy') {
          const isCopied = copiedId === act.id
          return (
            <button
              key={act.id}
              type="button"
              onClick={async () => {
                if (act.mailto_body || act.url) {
                  await navigator.clipboard.writeText(act.mailto_body || act.url || '')
                  setCopiedId(act.id)
                  setTimeout(() => setCopiedId(null), 1400)
                }
              }}
              className={cls}
            >
              {isCopied ? <Check className="h-3.5 w-3.5 shrink-0" /> : iconFor(act.kind)}
              <span className="truncate">{isCopied ? 'Copied' : act.label}</span>
            </button>
          )
        }
        if (!act.url) return null
        return (
          <a
            key={act.id}
            href={act.url}
            target="_blank"
            rel="noreferrer"
            className={cls}
          >
            {iconFor(act.kind)}
            <span className="max-w-[min(220px,70vw)] truncate">{act.label}</span>
          </a>
        )
      })}
    </div>
  )
}
