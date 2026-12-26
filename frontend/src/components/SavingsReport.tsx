// Weekly savings report (company admin): fuel saved, late deliveries avoided, decisions handled automatically
// and planning time saved, each with how it was worked out. GET /api/report/savings; Export CSV downloads
// /api/report/savings.csv; Print prints only this report (see .print-only in index.css).
import { useCallback, useEffect, useState } from 'react'
import { Download, Printer } from 'lucide-react'
import { num, t, tr } from '@/i18n'
import { API, api, authHeaders } from '@/lib/api'
import { eur } from '@/lib/fleet'
import { cn } from '@/lib/utils'
import { Btn, Panel, SampleTag } from './fm'

interface Figure { id: string; label: string; value: number; unit: string; sample: boolean; basis: string; how: string }
interface Report {
  company: string; week: string; label: string; from: string; to: string; sample: boolean; note: string | null
  figures: Figure[]; by_kind: { kind: string; label: string; auto: number; minutes_each: number; minutes: number }[]
  weeks: { week: string; label: string }[]
}
interface PastWeek {
  week: string; label: string; from: string; to: string; sample: boolean
  fuel_saved: number; late_avoided: number; auto_decisions: number; planning_time: number
}

function show(f: Figure) {
  if (f.unit === 'EUR') return eur(f.value)
  if (f.unit === 'hours') return `${num(f.value)} ${t.common.h}`
  return num(f.value)
}

export function SavingsReport() {
  const [week, setWeek] = useState<string | null>(null)
  const [r, setR] = useState<Report | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const load = useCallback(() => {
    api<Report>(`/api/report/savings${week ? `?week=${encodeURIComponent(week)}` : ''}`).then(d => { setR(d); setErr(null) })
      .catch(e => setErr(e instanceof Error ? e.message : String(e)))
  }, [week])
  useEffect(() => { load() }, [load])
  const [past, setPast] = useState<PastWeek[] | null>(null)
  useEffect(() => {
    api<{ weeks: PastWeek[] }>('/api/report/savings/weeks').then(d => setPast(d.weeks)).catch(() => setPast(null))
  }, [])

  async function exportCsv(wk: string) {
    try {
      const res = await fetch(`${API}/api/report/savings.csv?week=${encodeURIComponent(wk)}`, { headers: authHeaders() })
      if (!res.ok) throw new Error(t.common.error(res.status))
      const a = document.createElement('a')
      a.href = URL.createObjectURL(await res.blob())
      a.download = `fleetmind-savings-${wk}.csv`
      a.click()
      setTimeout(() => URL.revokeObjectURL(a.href), 1000)
    } catch (e) { setErr(e instanceof Error ? e.message : String(e)) }
  }

  const m = t.reports
  if (err && !r) return <Panel className="p-4 text-[13px] text-act-text">{m.cantLoadSavings(err)}</Panel>
  if (!r) return null
  return (
    <Panel className="print-only shrink-0 p-4 lg:max-h-[60vh] lg:overflow-y-auto scroll-thin print:max-h-none" aria-label={m.savings}>
      <div className="flex flex-wrap items-center gap-2">
        <h1 className="mr-1 text-[20px] font-extrabold tracking-[-0.3px]">{m.savings}</h1>
        <span className="text-[14px] text-muted-ink">{r.company} · {m.weekOf(tr(r.label), r.week)}</span>
        {r.sample && <SampleTag />}
        <div className="no-print ml-auto flex flex-wrap items-center gap-2">
          <select aria-label={m.week} value={r.week} onChange={e => setWeek(e.target.value)}
            className="min-h-9 rounded-[10px] border border-line bg-chip px-2 text-[13px] font-bold">
            {r.weeks.map((w, i) => <option key={w.week} value={w.week}>{i === 0 ? m.thisWeek(tr(w.label)) : tr(w.label)}</option>)}
          </select>
          <Btn size="sm" onClick={() => exportCsv(r.week)}><Download className="size-4" />{m.exportCsv}</Btn>
          <Btn size="sm" onClick={() => window.print()}><Printer className="size-4" />{m.print}</Btn>
        </div>
      </div>
      {r.note && <p className="mt-1.5 text-[13px] text-muted-ink">{tr(r.note)}</p>}
      <div className="mt-3 grid gap-2.5 sm:grid-cols-2 xl:grid-cols-4">
        {r.figures.map(f => (
          <section key={f.id} className="flex flex-col gap-1 rounded-[16px] bg-chip p-3">
            <div className="flex items-center gap-2">
              <span className="num text-[24px]">{show(f)}</span>
              {f.sample && <SampleTag />}
            </div>
            <h2 className="text-[14px] font-extrabold">{tr(f.label)}</h2>
            <p className="text-[12px] font-bold text-[var(--fm-park-text)]">{tr(f.basis)}</p>
            <details className="text-[12px] leading-[1.5] text-muted-ink" open>
              <summary className={cn('no-print cursor-pointer font-bold')}>{m.how}</summary>
              {tr(f.how)}
            </details>
          </section>
        ))}
      </div>
      <table className="mt-3 w-full text-left text-[13px]">
        <thead className="text-muted-ink">
          <tr><th className="py-1">{m.kind}</th><th className="py-1 text-right">{m.auto}</th>
            <th className="py-1 text-right">{m.minutesEach}</th><th className="py-1 text-right">{m.minutesSaved}</th></tr>
        </thead>
        <tbody>
          {r.by_kind.map(k => (
            <tr key={k.kind} className="border-t border-line">
              <td className="py-1.5 font-bold">{tr(k.label)}</td><td className="py-1.5 text-right tabular-nums">{k.auto}</td>
              <td className="py-1.5 text-right tabular-nums">{k.minutes_each}</td><td className="py-1.5 text-right tabular-nums">{k.minutes}</td>
            </tr>
          ))}
        </tbody>
      </table>
      {past && past.length > 0 && (
        <section className="no-print mt-4" aria-label={m.past}>
          <h2 className="text-[16px] font-extrabold">{m.past}</h2>
          <div className="scroll-thin overflow-x-auto">
            <table className="mt-1.5 w-full min-w-[560px] text-left text-[13px]">
              <thead className="text-muted-ink">
                <tr><th className="py-1">{m.week}</th><th className="py-1 text-right">{m.fuelSaved}</th>
                  <th className="py-1 text-right">{m.lateAvoided}</th><th className="py-1 text-right">{m.autoDecisions}</th>
                  <th className="py-1 text-right">{m.planningTime}</th><th className="py-1"><span className="sr-only">{m.actions}</span></th></tr>
              </thead>
              <tbody>
                {past.map((p, i) => (
                  <tr key={p.week} className={cn('border-t border-line', p.week === r.week && 'bg-chip')}>
                    <td className="py-1.5 font-bold">{i === 0 ? m.thisWeek(tr(p.label)) : tr(p.label)}
                      <span className="ml-1 font-normal text-muted-ink">{p.week}</span></td>
                    <td className="py-1.5 text-right tabular-nums">{eur(p.fuel_saved)}</td>
                    <td className="py-1.5 text-right tabular-nums">{p.late_avoided}</td>
                    <td className="py-1.5 text-right tabular-nums">{p.auto_decisions}</td>
                    <td className="py-1.5 text-right tabular-nums">{num(p.planning_time)} {t.common.h}</td>
                    <td className="py-1.5 text-right">
                      <div className="flex justify-end gap-1.5">
                        <Btn size="sm" onClick={() => setWeek(p.week)} disabled={p.week === r.week}
                          aria-label={m.openFor(tr(p.label))}>{m.open}</Btn>
                        <Btn size="sm" onClick={() => exportCsv(p.week)} aria-label={m.csvFor(tr(p.label))}>
                          <Download className="size-4" />CSV</Btn>
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}
    </Panel>
  )
}
