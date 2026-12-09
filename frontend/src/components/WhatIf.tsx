// What-if simulator: "what if this truck breaks down?" or "what if this order is added?".
// GET /api/whatif runs the change on a copy of the fleet next to a copy left alone; nothing real changes.
import { useEffect, useState } from 'react'
import { Dialog, DialogContent, DialogDescription, DialogTitle } from '@/components/ui/dialog'
import { api } from '@/lib/api'
import { eur, net, type AttentionItem } from '@/lib/fleet'
import type { FleetState, ProblemFix, TripPlan } from '@/lib/types'
import { cn } from '@/lib/utils'
import { Badge, Btn } from './fm'

export type WhatIfStart =
  | { kind: 'breakdown'; vehicle?: string }
  | { kind: 'order'; pickup?: string; dropoff?: string; weight?: number; urgent?: boolean }

interface JobRow {
  id: string; delivered: boolean; at: string | null; late: boolean; late_min: number; vehicle: string | null
  deadline: string; dropoff: string; pickup: string; priority: string; baseline_late_min?: number; baseline_vehicle?: string | null
}
interface WhatIfResult {
  ok: boolean
  scenario: { kind: string; text: string; job?: string | null; job_effect?: string | null; order?: string; deadline?: string }
  horizon_h: number
  newly_late: JobRow[]
  later: JobRow[]
  late_before: number
  late_after: number
  cost_delta: { energy_eur: number; repairs_eur: number; penalties_eur: number; total_eur: number } | null
  new_order?: (JobRow & { multi_day?: boolean; plan?: TripPlan | null; night_rest_at?: string | null }) | null
  revenue_eur?: number
  profit_eur?: number
  fix?: ProblemFix & { late_after_fix?: number }
  note: string
}

/** The "Needs you" card for a what-if that makes deliveries late (null when nothing gets late). */
function problemCard(res: WhatIfResult): AttentionItem | null {
  const rows = [...res.newly_late, ...res.later]
  if (!rows.length && !res.new_order?.late) return null
  const deliveries = [...(res.new_order?.late ? [res.new_order] : []), ...rows]
    .map(r => ({ id: r.id, pickup: r.pickup, dropoff: r.dropoff, deadline: r.deadline, late_min: r.late_min }))
  return { key: 'whatif', tone: 'watch', whatIf: true, title: `What-if: ${deliveries.length} late`,
    detail: `${res.scenario.text}.`, deliveries,
    fix: res.fix ? `${res.fix.text}${res.fix.result ? ` ${res.fix.result}` : ''}` : undefined,
    action: { label: 'Dismiss', kind: 'dismiss', id: 'whatif' } }
}

const place = (n: string) => n.replace(/\s*\(.*\)$/, '')

export function WhatIfDialog({ start, state, onClose, onProblem }: {
  start: WhatIfStart; state: FleetState; onClose: () => void
  onProblem?: (card: AttentionItem | null) => void     // shown in "Needs you" until dismissed or the next what-if
}) {
  const [kind, setKind] = useState<'breakdown' | 'order'>(start.kind)
  const [vehicle, setVehicle] = useState(start.kind === 'breakdown' ? start.vehicle ?? '' : '')
  const [repair, setRepair] = useState('150')
  const [o, setO] = useState(start.kind === 'order'
    ? { pickup: start.pickup ?? '', dropoff: start.dropoff ?? '', weight: String(start.weight ?? 5000), urgent: !!start.urgent }
    : { pickup: '', dropoff: '', weight: '5000', urgent: false })
  const [places, setPlaces] = useState<{ key: string; name: string }[]>([])
  const [res, setRes] = useState<WhatIfResult | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    api<{ places: { key: string; name: string }[] }>('/api/orders/board').then(d => setPlaces(d.places)).catch(() => {})
  }, [])

  const vehicles = state.vehicles.filter(v => !['broken', 'service'].includes(v.status)).sort((a, b) => a.id.localeCompare(b.id))
  const w = Number(o.weight)
  const ready = kind === 'breakdown' ? !!vehicle && Number(repair) >= 15
    : !!o.pickup && !!o.dropoff && o.pickup !== o.dropoff && w >= 1 && w <= 40000

  async function runIt() {
    setBusy(true)
    setErr(null)
    try {
      const p = new URLSearchParams(kind === 'breakdown'
        ? { kind, vehicle, repair_min: String(Math.round(Number(repair))) }
        : { kind, pickup: o.pickup, dropoff: o.dropoff, weight: String(Math.round(w)), urgent: String(o.urgent) })
      const r = await api<WhatIfResult>(`/api/whatif?${p}`)
      setRes(r)
      onProblem?.(problemCard(r))
    } catch (e) { setErr(e instanceof Error ? e.message : String(e)); setRes(null) }
    finally { setBusy(false) }
  }
  // a vehicle chosen from its sheet runs straight away
  useEffect(() => { if (start.kind === 'breakdown' && start.vehicle) runIt() }, [])   // eslint-disable-line react-hooks/exhaustive-deps

  const field = 'min-h-10 rounded-[12px] border border-line bg-chip px-3 text-[14px] text-ink outline-none focus-visible:border-amber'
  const rows = res ? [...res.newly_late.map(r => ({ ...r, newly: true })), ...res.later.map(r => ({ ...r, newly: false }))] : []
  return (
    <Dialog open onOpenChange={x => { if (!x) onClose() }}>
      <DialogContent className="glass max-h-[92vh] max-w-[640px] overflow-y-auto rounded-[22px] border-0 p-6 text-ink sm:max-w-[640px]">
        <DialogTitle className="text-[20px] font-extrabold tracking-[-0.3px]">What if…</DialogTitle>
        <DialogDescription className="text-[13px] text-muted-ink">Try a change on a copy of today. Nothing real changes.</DialogDescription>
        <div className="flex gap-1.5" role="tablist" aria-label="What to try">
          {(['breakdown', 'order'] as const).map(k => (
            <button key={k} role="tab" aria-selected={kind === k} onClick={() => { setKind(k); setRes(null) }}
              className={cn('min-h-9 rounded-full border px-3.5 text-[13px] font-bold', kind === k ? 'border-ink bg-ink text-[var(--fm-solid)]' : 'border-line hover:bg-chip')}>
              {k === 'breakdown' ? 'A vehicle breaks down' : 'An order is added'}
            </button>
          ))}
        </div>
        <form className="grid grid-cols-2 gap-3" onSubmit={e => { e.preventDefault(); if (ready) runIt() }}>
          {kind === 'breakdown' ? <>
            <label className="flex flex-col gap-1 text-[13px] font-bold">Vehicle
              <select value={vehicle} onChange={e => setVehicle(e.target.value)} className={field}>
                <option value="">Choose…</option>
                {vehicles.map(v => <option key={v.id} value={v.id}>{v.id} · {v.driver}{v.job_id ? ` · ${v.job_id}` : ''}</option>)}
              </select>
            </label>
            <label className="flex flex-col gap-1 text-[13px] font-bold">Repair takes (min)
              <input type="number" min={15} max={1440} step={15} value={repair} onChange={e => setRepair(e.target.value)} className={field} />
            </label>
          </> : <>
            <label className="flex flex-col gap-1 text-[13px] font-bold">Pickup
              <select value={o.pickup} onChange={e => setO(x => ({ ...x, pickup: e.target.value }))} className={field}>
                <option value="">Choose…</option>
                {places.map(p => <option key={p.key} value={p.key}>{p.name}</option>)}
              </select>
            </label>
            <label className="flex flex-col gap-1 text-[13px] font-bold">Drop-off
              <select value={o.dropoff} onChange={e => setO(x => ({ ...x, dropoff: e.target.value }))} className={field}>
                <option value="">Choose…</option>
                {places.filter(p => p.key !== o.pickup).map(p => <option key={p.key} value={p.key}>{p.name}</option>)}
              </select>
            </label>
            <label className="flex flex-col gap-1 text-[13px] font-bold">Weight (kg)
              <input type="number" min={1} max={40000} value={o.weight} onChange={e => setO(x => ({ ...x, weight: e.target.value }))} className={field} />
            </label>
            <label className="flex items-end gap-2 pb-2 text-[14px] font-bold">
              <input type="checkbox" checked={o.urgent} onChange={e => setO(x => ({ ...x, urgent: e.target.checked }))} className="size-5 accent-[var(--fm-amber)]" />Urgent
            </label>
          </>}
          <Btn tone="primary" type="submit" className="col-span-2" disabled={!ready || busy}>{busy ? 'Simulating…' : 'Show what happens'}</Btn>
        </form>
        {err && <p className="text-[13px] font-bold text-act-text">{err}</p>}
        {res && (
          <section aria-label="What happens" className="flex flex-col gap-3">
            <p className="text-[14px]"><b>{res.scenario.text}.</b>{res.scenario.job ? ` ${res.scenario.job}: ${res.scenario.job_effect}.` : ''}</p>
            {res.new_order && (
              <p className={cn('rounded-[12px] p-3 text-[14px] font-bold', res.new_order.late ? 'bg-act-tint text-act-text' : 'bg-good-tint text-good-text')}>
                The new order {res.new_order.delivered
                  ? `is delivered by ${res.new_order.vehicle} at ${res.new_order.at}${res.new_order.late ? `, ${res.new_order.late_min} min late` : `, on time (by ${res.new_order.deadline})`}`
                  : `isn’t delivered within ${res.horizon_h} h${res.new_order.vehicle ? '' : ': no vehicle could take it'}`}.
              </p>
            )}
            {res.new_order?.multi_day && (
              <p className="rounded-[12px] bg-load-tint p-3 text-[14px] text-load-text">
                <b>2-day trip.</b> More than one 9 h driving day, so the driver takes an 11 h night rest (EU 561/2006)
                {res.new_order.plan?.rest_start_str ? `: planned from ${res.new_order.plan.rest_start_str}${res.new_order.plan.rest_where ? `, ${res.new_order.plan.rest_where}` : ''}` : ''}
                {res.new_order.night_rest_at ? `; in this run the rest started at ${res.new_order.night_rest_at}` : ''}.
              </p>
            )}
            <div className="grid grid-cols-3 gap-2 text-center">
              <Stat label="Become late" value={String(res.newly_late.length)} tone={res.newly_late.length ? 'act' : 'good'} />
              <Stat label="Get later" value={String(res.later.length)} tone={res.later.length ? 'watch' : 'good'} />
              {res.cost_delta
                ? <Stat label="Extra cost" value={eur(res.cost_delta.total_eur)} tone={res.cost_delta.total_eur > 0 ? 'watch' : 'good'} />
                : <Stat label="Late orders" value={`${res.late_before} → ${res.late_after}`} tone="plain" />}
            </div>
            {res.cost_delta && (
              <p className="text-[13px] text-muted-ink">
                Fuel and charging {eur(res.cost_delta.energy_eur)} · repairs and towing {eur(res.cost_delta.repairs_eur)} · late penalties {eur(res.cost_delta.penalties_eur)}
                {res.revenue_eur != null && <> · the customer pays about {net(res.revenue_eur)}{res.profit_eur != null && `, so ${res.profit_eur >= 0 ? 'profit' : 'loss'} ${net(Math.abs(res.profit_eur))}`}</>}
              </p>
            )}
            {rows.length > 0 ? (
              <ul className="flex flex-col gap-1.5">
                {rows.map(r => (
                  <li key={r.id} className="flex items-start justify-between gap-3 rounded-[12px] bg-chip p-3 text-[14px]">
                    <div className="min-w-0">
                      <b>{r.id}</b> {place(r.pickup)} → {place(r.dropoff)}
                      <div className="text-[13px] text-muted-ink">
                        Due {r.deadline}. {r.delivered ? `Delivered ${r.at}` : 'Not delivered yet'}{r.vehicle ? ` by ${r.vehicle}` : ''}
                        {r.baseline_vehicle && r.baseline_vehicle !== r.vehicle ? ` (was ${r.baseline_vehicle})` : ''}.
                      </div>
                    </div>
                    <Badge tone={r.newly ? 'act' : 'watch'}>{r.newly ? `${r.late_min} min late` : `+${r.late_min - (r.baseline_late_min ?? 0)} min`}</Badge>
                  </li>
                ))}
              </ul>
            ) : <p className="rounded-[12px] bg-good-tint p-3 text-[14px] font-bold text-good-text">No other delivery gets late. The rest of the plan absorbs it.</p>}
            {res.fix && (
              <p className="rounded-[12px] bg-load-tint p-3 text-[14px] text-load-text">
                <b>Suggested fix:</b> {res.fix.text}{res.fix.result ? ` ${res.fix.result}` : ''}
                {problemCard(res) && <span className="mt-1 block text-[13px]">Also shown in Needs you until you dismiss it.</span>}
              </p>
            )}
            <p className="text-[12px] text-muted-ink">{res.note} Looked {res.horizon_h} h ahead.</p>
          </section>
        )}
      </DialogContent>
    </Dialog>
  )
}

function Stat({ label, value, tone }: { label: string; value: string; tone: 'act' | 'watch' | 'good' | 'plain' }) {
  const cls = { act: 'bg-act-tint text-act-text', watch: 'bg-watch-tint text-watch-text', good: 'bg-good-tint text-good-text', plain: 'bg-chip text-ink' }[tone]
  return (
    <div className={cn('rounded-[12px] p-2.5', cls)}>
      <div className="text-[20px] font-extrabold">{value}</div>
      <div className="text-[12px] font-bold">{label}</div>
    </div>
  )
}
