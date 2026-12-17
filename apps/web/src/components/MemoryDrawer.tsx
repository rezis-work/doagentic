import { Brain, Trash2, X } from 'lucide-react'
import { motion, AnimatePresence } from 'motion/react'
import type { MemoryItem } from '../api/client'

interface MemoryDrawerProps {
  open: boolean
  memories: MemoryItem[]
  onClose: () => void
  onDelete: (id: string) => void
}

export function MemoryDrawer({ open, memories, onClose, onDelete }: MemoryDrawerProps) {
  return (
    <AnimatePresence>
      {open && (
        <>
          <motion.div
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            exit={{ opacity: 0 }}
            onClick={onClose}
            className="fixed inset-0 z-40 bg-black/60 backdrop-blur-xs"
          />
          <motion.div
            initial={{ x: '100%' }}
            animate={{ x: 0 }}
            exit={{ x: '100%' }}
            transition={{ type: 'spring', stiffness: 360, damping: 34 }}
            className="fixed top-0 right-0 bottom-0 z-50 flex w-full max-w-md flex-col border-l border-white/10 bg-[#111319] p-6 shadow-2xl"
          >
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-2">
                <Brain className="h-5 w-5 text-violet-300" />
                <h2 className="text-lg font-semibold text-[#F4F2EC]">Agent Memory</h2>
              </div>
              <button
                type="button"
                onClick={onClose}
                className="rounded-lg p-1.5 text-zinc-400 hover:bg-white/10 hover:text-white"
              >
                <X className="h-4 w-4" />
              </button>
            </div>
            <p className="mt-1.5 text-xs leading-relaxed text-zinc-400">
              Stored as semantic embeddings in <span className="font-mono text-violet-300">pgvector</span>.
              Every tap and steer teaches your agent so you direct it less over time.
            </p>

            <div className="mt-5 flex-1 space-y-2.5 overflow-y-auto">
              {memories.length === 0 ? (
                <div className="rounded-xl border border-dashed border-white/10 p-6 text-center text-xs text-zinc-500">
                  No preferences learned yet. Pick options or steer a card and your agent will remember what you like.
                </div>
              ) : (
                memories.map((m) => (
                  <div
                    key={m.id}
                    className="flex items-start justify-between gap-3 rounded-xl border border-violet-400/15 bg-violet-500/[0.05] p-3.5"
                  >
                    <div>
                      <span className="inline-block rounded-full bg-violet-400/15 px-2 py-0.5 font-mono text-[10px] uppercase text-violet-200">
                        {m.category}
                      </span>
                      <p className="mt-1.5 text-xs leading-relaxed text-zinc-200">{m.content}</p>
                    </div>
                    <button
                      type="button"
                      onClick={() => onDelete(m.id)}
                      title="Forget this preference"
                      className="rounded-md p-1 text-zinc-500 hover:bg-rose-500/10 hover:text-rose-300"
                    >
                      <Trash2 className="h-3.5 w-3.5" />
                    </button>
                  </div>
                ))
              )}
            </div>
          </motion.div>
        </>
      )}
    </AnimatePresence>
  )
}
