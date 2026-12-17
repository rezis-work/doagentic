import { useEffect, useState } from 'react'
import { Download, Share, X } from 'lucide-react'
import { motion, AnimatePresence } from 'motion/react'

interface BeforeInstallPromptEvent extends Event {
  prompt: () => Promise<void>
  userChoice: Promise<{ outcome: 'accepted' | 'dismissed' }>
}

const DISMISS_KEY = 'do_agentic_pwa_dismissed'

export function InstallPwaBanner() {
  const [deferred, setDeferred] = useState<BeforeInstallPromptEvent | null>(null)
  const [iosTip, setIosTip] = useState(false)
  const [dismissed, setDismissed] = useState(() => {
    try {
      return localStorage.getItem(DISMISS_KEY) === '1'
    } catch {
      return false
    }
  })

  useEffect(() => {
    const standalone =
      window.matchMedia('(display-mode: standalone)').matches ||
      (window.navigator as unknown as { standalone?: boolean }).standalone === true
    if (standalone || dismissed) return

    const onBeforeInstall = (e: Event) => {
      e.preventDefault()
      setDeferred(e as BeforeInstallPromptEvent)
    }
    window.addEventListener('beforeinstallprompt', onBeforeInstall)

    const ua = window.navigator.userAgent
    const isIos = /iPad|iPhone|iPod/.test(ua) && !(window as unknown as { MSStream?: unknown }).MSStream
    if (isIos) {
      setIosTip(true)
    }

    return () => {
      window.removeEventListener('beforeinstallprompt', onBeforeInstall)
    }
  }, [dismissed])

  const dismiss = () => {
    setDismissed(true)
    setDeferred(null)
    setIosTip(false)
    try {
      localStorage.setItem(DISMISS_KEY, '1')
    } catch {
      // ignore
    }
  }

  const install = async () => {
    if (!deferred) return
    await deferred.prompt()
    const choice = await deferred.userChoice
    if (choice.outcome === 'accepted') {
      dismiss()
    }
  }

  const visible = !dismissed && (Boolean(deferred) || iosTip)

  return (
    <AnimatePresence>
      {visible && (
        <motion.div
          initial={{ opacity: 0, y: -6 }}
          animate={{ opacity: 1, y: 0 }}
          exit={{ opacity: 0, y: -6 }}
          className="mb-4 flex items-center justify-between gap-3 rounded-xl border border-white/[0.09] bg-[#13161E]/95 px-3.5 py-2.5 text-xs text-zinc-300"
        >
          <div className="flex min-w-0 items-center gap-2.5">
            {deferred ? (
              <Download className="h-4 w-4 shrink-0 text-amber-300" />
            ) : (
              <Share className="h-4 w-4 shrink-0 text-amber-300" />
            )}
            <span className="truncate">
              {deferred
                ? 'Install do. for a native full-screen mobile experience'
                : 'Install do. on iPhone: tap Share → Add to Home Screen'}
            </span>
          </div>

          <div className="flex shrink-0 items-center gap-1.5">
            {deferred && (
              <button
                type="button"
                onClick={() => void install()}
                className="rounded-lg bg-amber-300 px-3 py-1 text-[11px] font-semibold text-[#0B0C0F] transition hover:bg-amber-200"
              >
                Install
              </button>
            )}
            <button
              type="button"
              onClick={dismiss}
              aria-label="Dismiss install hint"
              className="rounded-md p-1 text-zinc-500 hover:bg-white/10 hover:text-zinc-200"
            >
              <X className="h-3.5 w-3.5" />
            </button>
          </div>
        </motion.div>
      )}
    </AnimatePresence>
  )
}
