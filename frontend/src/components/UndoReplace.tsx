// Undo for "Replace the sample fleet": until when, and what happens. Nothing is shown when there is nothing to undo.
// GET /api/setup, POST /api/setup/undo-replace; the server checks again whether it is still possible.
import { useCallback, useEffect, useState } from 'react'
import { Undo2 } from 'lucide-react'
import { toast } from 'sonner'
import { dateTime, t } from '@/i18n'
import { api } from '@/lib/api'
import { ConfirmDialog } from './Dialogs'
import { Btn } from './fm'

interface Undo { until: string; back: number; leave: string[] }

export function UndoReplace({ onDone }: { onDone?: () => void }) {
  const [undo, setUndo] = useState<Undo | null>(null)
  const [ask, setAsk] = useState(false)
  const load = useCallback(() => { api<{ undo: Undo | null }>('/api/setup').then(d => setUndo(d.undo)).catch(() => setUndo(null)) }, [])
  useEffect(load, [load])
  if (!undo) return null
  const m = t.setup
  const leave = undo.leave.length > 8 ? `${undo.leave.slice(0, 8).join(', ')} +${undo.leave.length - 8}` : undo.leave.join(', ')
  return (
    <section aria-label={m.undoTitle} className="flex flex-wrap items-center gap-3 rounded-[14px] bg-chip p-3.5">
      <div className="min-w-[200px] flex-1 text-[14px]">
        <b>{m.undoTitle}</b>
        <p className="text-[13px] text-muted-ink">{m.undoUntil(dateTime(undo.until))}</p>
      </div>
      <Btn tone="outline" onClick={() => setAsk(true)}><Undo2 className="size-4" />{m.undo}</Btn>
      {ask && <ConfirmDialog title={m.askUndo} help={m.undoHelp(undo.back, leave)} confirm={m.undo} onClose={() => { setAsk(false); load() }}
        onConfirm={async () => {
          const r = await api<{ back: number }>('/api/setup/undo-replace', {})
          toast.success(t.setup.undone(r.back))
          setAsk(false)
          setUndo(null)
          onDone?.()
        }} />}
    </section>
  )
}
