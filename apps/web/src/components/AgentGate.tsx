import { useEffect, useRef, useState } from 'react'
import {
  ArrowRight,
  Check,
  Copy,
  KeyRound,
  Loader2,
  Mic,
  MicOff,
  Sparkles,
} from 'lucide-react'
import { motion, AnimatePresence } from 'motion/react'
import {
  api,
  setSessionToken,
  type AwakenAgentResponse,
  type HandshakeResponse,
  type UserProfile,
} from '../api/client'

interface AgentGateProps {
  onAuthenticated: (user: UserProfile, greeting?: string) => void
}

type SpeechRecognitionCtor = new () => {
  lang: string
  interimResults: boolean
  maxAlternatives: number
  onresult: ((e: { results: ArrayLike<ArrayLike<{ transcript: string }>> }) => void) | null
  onerror: (() => void) | null
  onend: (() => void) | null
  start: () => void
  stop: () => void
}

function getSpeechCtor(): SpeechRecognitionCtor | null {
  const w = window as unknown as {
    SpeechRecognition?: SpeechRecognitionCtor
    webkitSpeechRecognition?: SpeechRecognitionCtor
  }
  return w.SpeechRecognition || w.webkitSpeechRecognition || null
}

export function AgentGate({ onAuthenticated }: AgentGateProps) {
  const [message, setMessage] = useState('')
  const [busy, setBusy] = useState(false)
  const [listening, setListening] = useState(false)
  const [errorMsg, setErrorMsg] = useState<string | null>(null)
  const [unknownReply, setUnknownReply] = useState<HandshakeResponse | null>(null)

  // Awaken flow (zero traditional signup form!)
  const [awakenOpen, setAwakenOpen] = useState(false)
  const [displayName, setDisplayName] = useState('')
  const [agentName, setAgentName] = useState('Atlas')
  const [customCode, setCustomCode] = useState('')
  const [minted, setMinted] = useState<AwakenAgentResponse | null>(null)
  const [copied, setCopied] = useState(false)

  const recRef = useRef<InstanceType<SpeechRecognitionCtor> | null>(null)
  const speechSupported = typeof window !== 'undefined' && Boolean(getSpeechCtor())

  useEffect(() => {
    return () => {
      recRef.current?.stop()
    }
  }, [])

  const submitHandshake = async (raw?: string) => {
    const text = (raw ?? message).trim()
    if (!text || busy) return
    setBusy(true)
    setErrorMsg(null)
    setUnknownReply(null)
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

  const toggleVoice = () => {
    const Ctor = getSpeechCtor()
    if (!Ctor) return
    if (listening) {
      recRef.current?.stop()
      setListening(false)
      return
    }
    const rec = new Ctor()
    rec.lang = 'en-US'
    rec.interimResults = false
    rec.maxAlternatives = 1
    rec.onresult = (e) => {
      const spoken = e.results?.[0]?.[0]?.transcript || ''
      if (spoken) {
        setMessage(spoken)
        void submitHandshake(spoken)
      }
    }
    rec.onerror = () => setListening(false)
    rec.onend = () => setListening(false)
    recRef.current = rec
    setListening(true)
    rec.start()
  }

  const submitAwaken = async (overrideCode?: string) => {
    if (busy) return
    setBusy(true)
    setErrorMsg(null)
    try {
      const res = await api.awaken(
        displayName.trim() || 'Director',
        agentName.trim() || 'Atlas',
        overrideCode ?? (customCode.trim() || undefined),
      )
      setSessionToken(res.token)
      setMinted(res)
      setUnknownReply(null)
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

  return (
    <div className="flex min-h-screen flex-col items-center justify-center px-4 py-12">
      <div className="w-full max-w-xl">
        {/* Breathing Agent Presence Orb */}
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
            className="mt-2 text-4xl sm:text-5xl leading-tight text-[#F4F2EC]"
            style={{ fontFamily: 'var(--font-serif)' }}
          >
            {minted ? 'Your agent is awake.' : 'Tell your agent your code.'}
          </h1>

          <p className="mt-2.5 max-w-md text-xs sm:text-sm leading-relaxed text-zinc-400">
            {minted
              ? minted.agent_reply
              : 'No email. No password forms. Speak or type your private agent code to unlock your Living Stage.'}
          </p>
        </div>

        {/* Minted Code Reveal Card */}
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
                  Your Private Agent Handshake Code
                </p>

                <div className="mt-4 flex items-center justify-center gap-2 rounded-xl border border-white/10 bg-[#0B0C0F] px-5 py-4">
                  <KeyRound className="h-4 w-4 shrink-0 text-amber-300" />
                  <code className="font-mono text-lg sm:text-xl tracking-wide text-amber-200 select-all">
                    {minted.agent_code}
                  </code>
                </div>

                <p className="mt-3 text-xs text-zinc-400">
                  Save this code once — protected with post-quantum{' '}
                  <span className="font-mono text-emerald-300">ML-DSA-65 + scrypt-512 + SHA3-512</span>{' '}
                  and never stored in plaintext. Just tell it to{' '}
                  <strong className="text-zinc-200">{minted.user.agent_name}</strong> anytime.
                </p>

                <div className="mt-6 flex flex-wrap items-center justify-center gap-2.5">
                  <button
                    type="button"
                    onClick={() => void copyCode(minted.agent_code)}
                    className="inline-flex items-center gap-1.5 rounded-xl border border-white/15 bg-white/[0.05] px-4 py-2.5 text-xs font-semibold text-[#F4F2EC] transition hover:bg-white/[0.1]"
                  >
                    {copied ? <Check className="h-3.5 w-3.5 text-emerald-400" /> : <Copy className="h-3.5 w-3.5" />}
                    <span>{copied ? 'Code Copied' : 'Copy Code'}</span>
                  </button>

                  <button
                    type="button"
                    onClick={() => onAuthenticated(minted.user, minted.agent_reply)}
                    className="inline-flex items-center gap-1.5 rounded-xl bg-amber-300 px-5 py-2.5 text-xs font-semibold text-[#0B0C0F] transition hover:bg-amber-200"
                  >
                    <span>Enter Living Stage</span>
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
              className="mt-8 space-y-4"
            >
              {/* Single Tactile Handshake Input */}
              <div className="rounded-2xl border border-white/[0.1] bg-[#13151B]/95 p-3 shadow-[0_24px_60px_-30px_rgba(0,0,0,0.95)] focus-within:border-amber-300/45 transition">
                <div className="flex items-center gap-2">
                  <input
                    type="text"
                    value={message}
                    onChange={(e) => setMessage(e.target.value)}
                    onKeyDown={(e) => {
                      if (e.key === 'Enter') void submitHandshake()
                    }}
                    placeholder="Say or type your code (e.g. amber-cedar-origami-482)..."
                    autoFocus
                    className="flex-1 bg-transparent px-3 py-2.5 text-sm sm:text-base text-[#F4F2EC] placeholder:text-zinc-500 focus:outline-none"
                  />

                  {speechSupported && (
                    <button
                      type="button"
                      onClick={toggleVoice}
                      title={listening ? 'Stop listening' : 'Speak your code to your agent'}
                      className={`inline-flex h-10 w-10 shrink-0 items-center justify-center rounded-xl border transition ${
                        listening
                          ? 'border-emerald-400/60 bg-emerald-400/20 text-emerald-200'
                          : 'border-white/10 bg-white/[0.04] text-zinc-400 hover:border-white/20 hover:text-white'
                      }`}
                    >
                      {listening ? <MicOff className="h-4 w-4" /> : <Mic className="h-4 w-4" />}
                    </button>
                  )}

                  <button
                    type="button"
                    disabled={!message.trim() || busy}
                    onClick={() => void submitHandshake()}
                    className="inline-flex h-10 shrink-0 items-center gap-1.5 rounded-xl bg-amber-300 px-4 text-xs font-semibold text-[#0B0C0F] transition hover:bg-amber-200 disabled:opacity-40"
                  >
                    {busy ? (
                      <Loader2 className="h-4 w-4 animate-spin" />
                    ) : (
                      <>
                        <span>Unlock</span>
                        <ArrowRight className="h-3.5 w-3.5" />
                      </>
                    )}
                  </button>
                </div>
              </div>

              {errorMsg && (
                <p className="text-center text-xs text-rose-300">{errorMsg}</p>
              )}

              {/* Concierge Morph Card when code is not recognized yet */}
              <AnimatePresence>
                {unknownReply && (
                  <motion.div
                    initial={{ opacity: 0, y: 8 }}
                    animate={{ opacity: 1, y: 0 }}
                    exit={{ opacity: 0, y: -6 }}
                    className="rounded-2xl border border-amber-300/25 bg-amber-300/[0.05] p-5"
                  >
                    <p className="text-xs leading-relaxed text-amber-100/90">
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
                          Wake new agent with “{unknownReply.extracted_code}”
                        </button>
                      )}
                      <button
                        type="button"
                        disabled={busy}
                        onClick={() => void submitAwaken(unknownReply.suggested_code || undefined)}
                        className="rounded-xl border border-white/15 bg-white/[0.05] px-3.5 py-2 text-xs font-medium text-[#F4F2EC] transition hover:bg-white/[0.1]"
                      >
                        Mint fresh code ({unknownReply.suggested_code})
                      </button>
                    </div>
                  </motion.div>
                )}
              </AnimatePresence>

              {/* First-time quiet toggle to awaken a new private agent */}
              <div className="pt-2 text-center">
                {!awakenOpen ? (
                  <button
                    type="button"
                    onClick={() => {
                      setAwakenOpen(true)
                      setUnknownReply(null)
                    }}
                    className="inline-flex items-center gap-1.5 text-xs text-zinc-400 transition hover:text-amber-200"
                  >
                    <span>First time here? Wake a new private agent</span>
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
                        Awaken Private Agent
                      </span>
                      <button
                        type="button"
                        onClick={() => setAwakenOpen(false)}
                        className="text-xs text-zinc-500 hover:text-zinc-300"
                      >
                        Cancel
                      </button>
                    </div>

                    <div className="mt-4 grid gap-3 sm:grid-cols-2">
                      <div>
                        <label className="text-[11px] text-zinc-400">What should it call you?</label>
                        <input
                          type="text"
                          value={displayName}
                          onChange={(e) => setDisplayName(e.target.value)}
                          placeholder="e.g. Revaz"
                          className="mt-1 w-full rounded-xl border border-white/10 bg-[#0B0C0F] px-3 py-2 text-xs text-[#F4F2EC] placeholder:text-zinc-600 focus:border-amber-300/40 focus:outline-none"
                        />
                      </div>
                      <div>
                        <label className="text-[11px] text-zinc-400">Name your agent</label>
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
                        Custom secret code <span className="text-zinc-600">(optional — leave blank to mint one)</span>
                      </label>
                      <input
                        type="text"
                        value={customCode}
                        onChange={(e) => setCustomCode(e.target.value)}
                        onKeyDown={(e) => {
                          if (e.key === 'Enter') void submitAwaken()
                        }}
                        placeholder="e.g. tbilisi-espresso-88"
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
                        <span>Awaken & Mint Code</span>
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
