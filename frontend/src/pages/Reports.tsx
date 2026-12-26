import { useEffect, useState } from 'react'
import { api } from '@/lib/api'
import { euro, num, pick, t, tr } from '@/i18n'
import { eur, personOf } from '@/lib/fleet'
import type { FleetState } from '@/lib/types'
import { cn } from '@/lib/utils'
import { Badge, Panel } from '@/components/fm'
import { SavingsReport } from '@/components/SavingsReport'
import { Invoices } from '@/components/Invoices'

type What = 'orders' | 'approvals' | 'decisions'
type Row = Record<string, unknown>

/** Reports: today's totals and the saved history (kept across restarts, from /api/history). */
export function ReportsPage({ state, onSettings }: { state: FleetState; onSettings?: () => void }) {
  const [what, setWhat] = useState<What>('orders')
  const [rows, setRows] = useState<Row[] | null>(null)
  const [err, setErr] = useState<string | null>(null)
  useEffect(() => {
    setRows(null)
    api<Record<string, Row[]>>(`/api/history/${what}?limit=200`).then(d => { setRows(d[what]); setErr(null) })
      .catch(e => setErr(e instanceof Error ? e.message : String(e)))
  }, [what])
  const k = state.kpi, m = t.reports, c = m.col, vat = t.common.exclVat
  // what your role may not see has no tile; what nobody measures (a live company's costs) says so, and is never 0
  const known = (v: number | null | undefined, show: (v: number) => string) => v == null ? t.map.notKnown : show(v)
  const costs = k.costs_known != null, eur0 = (v: number) => eur(v)
  const tiles: [string, string][] = [
    [String(k.delivered), m.tile.delivered], [`${num(k.on_time_pct)}%`, m.tile.onTime], [num(Math.round(k.km)), m.tile.km],
    ...(costs ? [[known(k.fuel_cost, v => eur(v + (k.energy_cost ?? 0))), m.tile.fuel] as [string, string],
      [known(k.fuel_savings, eur0), m.tile.saved] as [string, string], [known(k.cost_per_km, v => euro(v, 2)), m.tile.perKm] as [string, string]] : []),
    ...(k.revenue != null ? [[eur(k.revenue), m.tile.revenue(vat)] as [string, string], [known(k.profit, eur0), m.tile.profit(vat)] as [string, string]] : []),
    [known(k.co2_kg, v => num(Math.round(v))), m.tile.co2], [`${k.auto_decisions} / ${k.approvals_done}`, m.tile.decisions],
  ]
  const cols: Record<What, [string, (r: Row) => string][]> = {
    orders: [[c.order, r => String(r.id)], [c.route, r => `${r.pickup} → ${r.dropoff}`], [c.load, r => `${num(Number(r.weight))} ${t.common.kg} ${tr(String(r.cargo))}`],
      [c.status, r => pick(t.common.order, String(r.status)) ?? String(r.status)], [c.vehicle, r => String(r.vehicle ?? '—')], [c.late, r => (r.late ? t.common.yes : '')]],
    approvals: [[c.id, r => String(r.id)], [c.decision, r => tr(String(r.title))], [c.state, r => pick(m.state, String(r.state)) ?? String(r.state)],
      [c.by, r => String(r.decided_by ?? '—')], [c.when, r => tr(String(r.decided_sim ?? r.created_sim ?? ''))]],
    decisions: [[c.when, r => tr(String(r.sim_time))], [c.who, r => personOf(String(r.agent))], [c.what, r => tr(String(r.text))]],
  }
  return (
    <div className="scroll-thin flex min-h-0 flex-1 flex-col gap-3 overflow-y-auto">
      {state.me.role === 'logistics_admin' && <SavingsReport />}
      {state.me.role === 'logistics_admin' && <Invoices onSettings={onSettings} />}
      <Panel className="grid grid-cols-2 gap-2 p-4 sm:grid-cols-3 lg:grid-cols-5">
        {tiles.map(([b, label]) => (
          <div key={label}className="rounded-[16px] bg-chip p-3"><div className="num text-[22px]">{b}</div><div className="text-[13px] text-muted-ink">{label}</div></div>
        ))}
      </Panel>
      <Panel className="flex min-h-[320px] flex-1 flex-col p-4">
        <div className="mb-3 flex flex-wrap items-center gap-2">
          <h1 className="mr-2 text-[20px] font-extrabold tracking-[-0.3px]">{m.history}</h1>
          {(['orders', 'approvals', 'decisions'] as What[]).map(w => (
            <button key={w} onClick={() => setWhat(w)} aria-pressed={what === w}
              className={cn('min-h-9 rounded-full px-3.5 text-[13px] font-bold', what === w ? 'bg-ink text-[var(--fm-solid)]' : 'bg-chip text-ink')}>
              {m.what[w]}
            </button>
          ))}
          <Badge className="ml-auto">{m.kept}</Badge>
        </div>
        {err && <p className="text-[13px] text-act-text">{m.cantLoad(err)}</p>}
        {!rows && !err && <p className="text-[13px] text-muted-ink">{t.common.loading}</p>}
        {rows && (
          <div className="scroll-thin min-h-0 flex-1 overflow-auto" tabIndex={0} role="region" aria-label={m.history}>
            <table className="w-full text-left text-[13px]">
              <thead className="sticky top-0 bg-[var(--fm-solid)] text-muted-ink">
                <tr>{cols[what].map(([h]) => <th key={h} className="px-2 py-2 font-bold">{h}</th>)}</tr>
              </thead>
              <tbody>
                {rows.map((r, i) => (
                  <tr key={i} className="border-t border-line">{cols[what].map(([h, f]) => <td key={h} className="px-2 py-2 align-top">{f(r)}</td>)}</tr>
                ))}
                {rows.length === 0 && <tr><td className="px-2 py-4 text-muted-ink" colSpan={9}>{m.empty}</td></tr>}
              </tbody>
            </table>
          </div>
        )}
      </Panel>
    </div>
  )
}
