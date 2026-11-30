// Weekly savings report (company admin): fuel saved, late deliveries avoided, decisions handled automatically
// and planning time saved, each with how it was worked out. GET /api/report/savings; Export CSV downloads
// /api/report/savings.csv; Print prints only this report (see .print-only in index.css).
import { useCallback, useEffect, useState } from 'react'
import { Download, Printer } from 'lucide-react'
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

function show(f: Figure) {
  if (f.unit === 'EUR') return eur(f.value)
  if (f.unit === 'hours') return `${f.value} h`
  return String(f.value)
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

  async function exportCsv() {
    if (!r) return
    try {
      const res = await fetch(`${API}/api/report/savings.csv?week=${encodeURIComponent(r.week)}`, { headers: authHeaders() })
      if (!res.ok) throw new Error(`Error ${res.status}`)
      const a = document.createElement('a')
      a.href = URL.createObjectURL(await res.blob())
      a.download = `fleetmind-savings-${r.week}.csv`
      a.click()
      setTimeout(() => URL.revokeObjectURL(a.href), 1000)
    } catch (e) { setErr(e instanceof Error ? e.message : String(e)) }
  }

  if (err && !r) return <Panel className="p-4 text-[13px] text-act-text">Couldn't load the savings report: {err}</Panel>
  if (!r) return null
  return (
    <Panel className="print-only max-h-[60vh] shrink-0 overflow-y-auto p-4 scroll-thin print:max-h-none" aria-label="Savings report">
      <div className="flex flex-wrap items-center gap-2">
        <h1 className="mr-1 text-[20px] font-extrabold tracking-[-0.3px]">Savings report</h1>
        <span className="text-[14px] text-muted-ink">{r.company} · week {r.label} ({r.week})</span>
        {r.sample && <SampleTag />}
        <div className="no-print ml-auto flex flex-wrap items-center gap-2">
          <select aria-label="Week" value={r.week} onChange={e => setWeek(e.target.value)}
            className="min-h-9 rounded-[10px] border border-line bg-chip px-2 text-[13px] font-bold">
            {r.weeks.map((w, i) => <option key={w.week} value={w.week}>{i === 0 ? `This week (${w.label})` : w.label}</option>)}
          </select>
          <Btn size="sm" onClick={exportCsv}><Download className="size-4" />Export CSV</Btn>
          <Btn size="sm" onClick={() => window.print()}><Printer className="size-4" />Print</Btn>
        </div>
      </div>
      {r.note && <p className="mt-1.5 text-[13px] text-muted-ink">{r.note}</p>}
      <div className="mt-3 grid gap-2.5 sm:grid-cols-2 xl:grid-cols-4">
        {r.figures.map(f => (
          <section key={f.id} className="flex flex-col gap-1 rounded-[16px] bg-chip p-3">
            <div className="flex items-center gap-2">
              <span className="num text-[24px]">{show(f)}</span>
              {f.sample && <SampleTag />}
            </div>
            <h2 className="text-[14px] font-extrabold">{f.label}</h2>
            <p className="text-[12px] font-bold text-[var(--fm-park-text)]">{f.basis}</p>
            <details className="text-[12px] leading-[1.5] text-muted-ink" open>
              <summary className={cn('no-print cursor-pointer font-bold')}>How it was worked out</summary>
              {f.how}
            </details>
          </section>
        ))}
      </div>
      <table className="mt-3 w-full text-left text-[13px]">
        <thead className="text-muted-ink">
          <tr><th className="py-1">Kind of decision</th><th className="py-1 text-right">Handled automatically</th>
            <th className="py-1 text-right">Minutes each by hand</th><th className="py-1 text-right">Minutes saved</th></tr>
        </thead>
        <tbody>
          {r.by_kind.map(k => (
            <tr key={k.kind} className="border-t border-line">
              <td className="py-1.5 font-bold">{k.label}</td><td className="py-1.5 text-right tabular-nums">{k.auto}</td>
              <td className="py-1.5 text-right tabular-nums">{k.minutes_each}</td><td className="py-1.5 text-right tabular-nums">{k.minutes}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </Panel>
  )
}
