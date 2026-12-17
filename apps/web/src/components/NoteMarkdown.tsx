import type { ReactNode } from 'react'

interface NoteMarkdownProps {
  content: string
  compact?: boolean
}

const INLINE_TOKEN_RE =
  /(\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)|`([^`]+)`|\*\*([^*]+)\*\*|\*([^*]+)\*|(https?:\/\/[^\s<>)]+))/g

function renderInline(text: string): ReactNode[] {
  const nodes: ReactNode[] = []
  let lastIndex = 0
  let match: RegExpExecArray | null
  let key = 0

  INLINE_TOKEN_RE.lastIndex = 0
  while ((match = INLINE_TOKEN_RE.exec(text)) !== null) {
    if (match.index > lastIndex) {
      nodes.push(text.slice(lastIndex, match.index))
    }

    if (match[2] && match[3]) {
      nodes.push(
        <a
          key={`lnk_${key++}`}
          href={match[3]}
          target="_blank"
          rel="noopener noreferrer"
          className="text-amber-300 underline decoration-amber-300/40 underline-offset-2 transition hover:text-amber-200"
        >
          {match[2]}
        </a>,
      )
    } else if (match[4]) {
      nodes.push(
        <code
          key={`code_${key++}`}
          className="rounded bg-white/[0.08] px-1.5 py-0.5 font-mono text-[0.88em] text-amber-200"
        >
          {match[4]}
        </code>,
      )
    } else if (match[5]) {
      nodes.push(
        <strong key={`b_${key++}`} className="font-semibold text-[#F4F2EC]">
          {match[5]}
        </strong>,
      )
    } else if (match[6]) {
      nodes.push(
        <em key={`i_${key++}`} className="italic text-zinc-200">
          {match[6]}
        </em>,
      )
    } else if (match[7]) {
      nodes.push(
        <a
          key={`url_${key++}`}
          href={match[7]}
          target="_blank"
          rel="noopener noreferrer"
          className="break-all text-amber-300 underline decoration-amber-300/40 underline-offset-2 transition hover:text-amber-200"
        >
          {match[7]}
        </a>,
      )
    }

    lastIndex = match.index + match[0].length
  }

  if (lastIndex < text.length) {
    nodes.push(text.slice(lastIndex))
  }
  return nodes
}

export function NoteMarkdown({ content, compact = false }: NoteMarkdownProps) {
  const lines = (content || '').replace(/\r\n/g, '\n').split('\n')
  const blocks: ReactNode[] = []
  let i = 0
  let key = 0

  while (i < lines.length) {
    const line = lines[i]
    const trimmed = line.trim()

    if (!trimmed) {
      i++
      continue
    }

    // Fenced code block
    if (trimmed.startsWith('```')) {
      const codeLines: string[] = []
      i++
      while (i < lines.length && !lines[i].trim().startsWith('```')) {
        codeLines.push(lines[i])
        i++
      }
      if (i < lines.length) i++
      blocks.push(
        <pre
          key={`pre_${key++}`}
          className="overflow-x-auto rounded-xl border border-white/[0.08] bg-[#0B0C0F] p-3 font-mono text-xs leading-relaxed text-emerald-200/90"
        >
          <code>{codeLines.join('\n')}</code>
        </pre>,
      )
      continue
    }

    // Horizontal rule
    if (/^(-{3,}|\*{3,}|_{3,})$/.test(trimmed)) {
      blocks.push(<hr key={`hr_${key++}`} className="border-white/[0.08]" />)
      i++
      continue
    }

    // Headings (#, ##, ###)
    const hMatch = trimmed.match(/^(#{1,3})\s+(.+)$/)
    if (hMatch) {
      const level = hMatch[1].length
      const headingText = hMatch[2].trim()
      if (level === 1) {
        blocks.push(
          <h3
            key={`h1_${key++}`}
            className={`${compact ? 'text-sm' : 'text-lg'} font-semibold tracking-tight text-[#F4F2EC]`}
            style={{ fontFamily: 'var(--font-serif)' }}
          >
            {renderInline(headingText)}
          </h3>,
        )
      } else if (level === 2) {
        blocks.push(
          <h4
            key={`h2_${key++}`}
            className={`${compact ? 'text-xs' : 'pt-1 text-[13px]'} font-mono uppercase tracking-wider text-amber-200/90`}
          >
            {renderInline(headingText)}
          </h4>,
        )
      } else {
        blocks.push(
          <h5
            key={`h3_${key++}`}
            className={`${compact ? 'text-xs' : 'text-sm'} font-semibold text-zinc-100`}
          >
            {renderInline(headingText)}
          </h5>,
        )
      }
      i++
      continue
    }

    // Callout / Blockquote
    if (trimmed.startsWith('>')) {
      const quoteLines: string[] = []
      while (i < lines.length && lines[i].trim().startsWith('>')) {
        quoteLines.push(lines[i].trim().replace(/^>\s?/, ''))
        i++
      }
      blocks.push(
        <blockquote
          key={`bq_${key++}`}
          className="rounded-r-xl border-l-2 border-amber-300/60 bg-amber-300/[0.05] px-3.5 py-2.5 text-zinc-200/95 italic"
        >
          {renderInline(quoteLines.join(' '))}
        </blockquote>,
      )
      continue
    }

    // Unordered list
    if (/^[-*•]\s+/.test(trimmed)) {
      const items: string[] = []
      while (i < lines.length && /^[-*•]\s+/.test(lines[i].trim())) {
        items.push(lines[i].trim().replace(/^[-*•]\s+/, ''))
        i++
      }
      blocks.push(
        <ul key={`ul_${key++}`} className="space-y-1.5 pl-1">
          {items.map((item, idx) => (
            <li key={idx} className="flex items-start gap-2.5">
              <span className="mt-2 h-1.5 w-1.5 shrink-0 rounded-full bg-amber-300/80" />
              <span className="min-w-0 flex-1 break-words">{renderInline(item)}</span>
            </li>
          ))}
        </ul>,
      )
      continue
    }

    // Ordered list
    if (/^\d+\.\s+/.test(trimmed)) {
      const items: string[] = []
      while (i < lines.length && /^\d+\.\s+/.test(lines[i].trim())) {
        items.push(lines[i].trim().replace(/^\d+\.\s+/, ''))
        i++
      }
      blocks.push(
        <ol key={`ol_${key++}`} className="space-y-1.5 pl-1">
          {items.map((item, idx) => (
            <li key={idx} className="flex items-start gap-2.5">
              <span className="mt-0.5 shrink-0 font-mono text-[11px] font-semibold text-amber-300/85">
                {idx + 1}.
              </span>
              <span className="min-w-0 flex-1 break-words">{renderInline(item)}</span>
            </li>
          ))}
        </ol>,
      )
      continue
    }

    // Regular paragraph (group contiguous plain lines)
    const paraLines: string[] = []
    while (
      i < lines.length &&
      lines[i].trim() !== '' &&
      !/^(#{1,3}\s+|[-*•]\s+|\d+\.\s+|>|```|(-{3,}|\*{3,}|_{3,})$)/.test(lines[i].trim())
    ) {
      paraLines.push(lines[i].trim())
      i++
    }
    blocks.push(
      <p key={`p_${key++}`} className="break-words leading-relaxed">
        {renderInline(paraLines.join(' '))}
      </p>,
    )
  }

  return (
    <div
      className={
        compact
          ? 'space-y-1.5 text-xs leading-relaxed text-zinc-300'
          : 'space-y-3.5 text-sm leading-relaxed text-zinc-200'
      }
    >
      {blocks}
    </div>
  )
}
