// Autonomy metrics (AI activity): per week and per kind of action, how many decisions the AI team made on
// its own, how many it sent to a person for approval, and how many of its own a person undid.
// GET /api/autonomy; the definitions come from the server ("how") so the page and the numbers agree.
import { useCallback, useEffect, useState } from 'react'
import { ChevronDown } from 'lucide-react'
import { pick, t, tr } from '@/i18n'
import { api } from '@/lib/api'
import { cn } from '@/lib/utils'

interface Counts { auto: number; approval: number; undone: number; decisions: number; autonomy_pct: number | null; undo_pct: number | null }
interface Week { week: string; label: string; kinds: Record<string, Counts>; total: Counts }
interface AutonomyData { weeks: Week[]; kinds: Record<string, string>; how: Record<string, string> }


const pct = (x: number | null) => (x == null ? '—' : `${Math.round(x)}%`)

export function AutonomyPanel() {
  const [data, setData] = useState<AutonomyData | null>(null)
  const [open, setOpen] = useState(false)
  const [wi, setWi] = useState(0)
  const load = useCallback(() => {
    api<AutonomyData>('/api/autonomy?weeks=6').then(setData).catch(() => { /* keep the last numbers */ })
  }, [])
  useEffect(() => { load(); const timer = window.setInterval(load, 20000); return () => window.clearInterval(timer) }, [load])
  if (!data) return null
  const w = data.weeks[wi] ?? data.weeks[0]
  const sum = w.total, a = t.activity
  const autonomy = tr(data.how.autonomy_rate), undo = tr(data.how.undo_rate)
  return (
    <section aria-label={a.autonomy} className="mt-3 rounded-[14px] bg-chip px-3.5 py-2.5">
      <button onClick={() => setOpen(o => !o)} aria-expanded={open}
        className="flex w-full flex-wrap items-center gap-x-4 gap-y-1 text-left text-[13px] focus-visible:outline-2 focus-visible:outline-amber">
        <span className="font-extrabold">{wi === 0 ? a.thisWeek : tr(w.label)}</span>
        <span title={autonomy}><b className="text-[15px]">{pct(sum.autonomy_pct)}</b> {a.autonomyRate}</span>
        <span title={undo}><b className="text-[15px]">{pct(sum.undo_pct)}</b> {a.undoRate}</span>
        <span className="text-muted-ink">{a.counts(sum.auto, sum.approval, sum.undone)}</span>
        <ChevronDown className={cn('ml-auto size-4 transition-transform', open && 'rotate-180')} aria-hidden="true" />
      </button>
      {open && (
        <div className="mt-2.5 flex flex-col gap-2.5">
          <div role="group" aria-label={a.week} className="flex flex-wrap gap-1.5">
            {data.weeks.map((x, i) => (
              <button key={x.week} onClick={() => setWi(i)} aria-pressed={i === wi} title={x.week}
                className={cn('min-h-8 rounded-full px-3 text-[12px] font-bold', i === wi ? 'bg-ink text-[var(--fm-solid)]' : 'bg-[var(--fm-solid)] text-ink')}>
                {i === 0 ? a.thisWeek : tr(x.label)}
              </button>
            ))}
          </div>
          <div className="scroll-thin overflow-x-auto"><table className="w-full min-w-[520px] text-left text-[13px]">
            <thead className="text-muted-ink">
              <tr><th className="py-1 pr-2">{a.kindOfAction}</th><th className="px-2 py-1 text-right">{a.onItsOwn}</th><th className="px-2 py-1 text-right">{a.neededApproval}</th>
                <th className="px-2 py-1 text-right">{a.undone}</th><th className="px-2 py-1 text-right">{a.autonomyRate}</th><th className="py-1 pl-2 text-right">{a.undoRate}</th></tr>
            </thead>
            <tbody>
              {Object.keys(data.kinds).map(k => {
                const c = w.kinds[k]
                return (
                  <tr key={k} className="border-t border-line">
                    <td className="py-1.5 pr-2 font-bold">{pick(t.common.kind, k) ?? tr(data.kinds[k])}</td>
                    <td className="px-2 py-1.5 text-right tabular-nums">{c.auto}</td>
                    <td className="px-2 py-1.5 text-right tabular-nums">{c.approval}</td>
                    <td className="px-2 py-1.5 text-right tabular-nums">{c.undone}</td>
                    <td className="px-2 py-1.5 text-right font-bold tabular-nums">{pct(c.autonomy_pct)}</td>
                    <td className={cn('py-1.5 pl-2 text-right font-bold tabular-nums', (c.undo_pct ?? 0) >= 20 && 'text-watch-text')}>{pct(c.undo_pct)}</td>
                  </tr>
                )
              })}
            </tbody>
          </table></div>
          <p className="text-[12px] leading-[1.5] text-muted-ink">
            {a.how(autonomy, undo, tr(data.how.week), tr(data.how.counted))}
          </p>
        </div>
      )}
    </section>
  )
}
