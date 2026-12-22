// Orders board (design/reference/orders.reference.html): New, Assigned, In progress, Delivered, Problem.
// New cards show the rules engine's suggestion with a one-click amber Assign. Problem cards get a
// 2px red border and the proposed fix. Prices only reach the company admin (the server strips them).
import { useCallback, useEffect, useState } from 'react'
import { AlertTriangle, Calculator, Camera, ClipboardPaste, Moon } from 'lucide-react'
import { Dialog, DialogContent, DialogDescription, DialogTitle } from '@/components/ui/dialog'
import { api } from '@/lib/api'
import { eur, EXCL_VAT, net, RATE_FIELDS } from '@/lib/fleet'
import type { Approval, FleetState, Job, TripPlan } from '@/lib/types'
import { cn } from '@/lib/utils'
import { Badge, Btn, SampleTag } from '@/components/fm'
import { OrderPhotos } from '@/components/OrderPhotos'

export interface NewOrder { pickup: string; dropoff: string; weight: number; cargo?: string; priority: string; deadline?: string; customer?: string }

export interface Suggestion { vehicle: string; type: string; driver: string; deadhead_km: number; eta: string; on_time: boolean; energy_cost_eur?: number; plan?: TripPlan | null }

/** "2-day trip: night rest 11 h from Day 1 19:40, about 120 km after Port of Liepaja; arrives Day 2 10:05". */
function planText(p: TripPlan) {
  const rest = p.rest_start_str ? `night rest ${Math.round((p.rest_min ?? 660) / 60)} h from ${p.rest_start_str}${p.rest_where ? `, ${p.rest_where}` : ''}; ` : ''
  return `2-day trip: ${rest}arrives ${p.arrive_str}`
}
const planTitle = (p: TripPlan) => `${p.drive_h} h of driving at ${p.kmh} km/h, ${p.breaks} break${p.breaks === 1 ? '' : 's'}. ${p.rule}.`
export interface DeliveredJob extends Job { delivered_str: string | null }
export interface CostBreakdown {
  vehicle_type: string; vehicle_label: string; km: number; empty_km: number; driver_hours: number
  energy_eur: number; energy_unit: string; driver_eur: number; tolls_eur: number; cost_eur: number
}
/** Price vs cost of one order. Only the company admin gets these (the server leaves them out for others). */
export interface Economics {
  price_eur: number; cost_eur: number; profit_eur: number; margin_pct: number; target_margin_pct: number
  loses_money: boolean; under_margin: boolean; breakdown: CostBreakdown
}
interface Board {
  places: { key: string; name: string }[]; suggestions: Record<string, Suggestion>; delivered: DeliveredJob[]
  economics?: Record<string, Economics>; target_margin_pct?: number
}

type Col = 'new' | 'assigned' | 'progress' | 'delivered' | 'problem'
const COLS: { id: Col; title: string; dot: string }[] = [
  { id: 'new', title: 'New', dot: 'var(--fm-ink)' },
  { id: 'assigned', title: 'Assigned', dot: 'var(--fm-load)' },
  { id: 'progress', title: 'In progress', dot: 'var(--fm-good)' },
  { id: 'delivered', title: 'Delivered', dot: 'var(--fm-park-dot)' },
  { id: 'problem', title: 'Problem', dot: 'var(--fm-act)' },
]

const BOARD_POLL_MS = 5000

export function columnOf(j: Job, s: FleetState): Col {
  if (j.status === 'delivered') return 'delivered'
  const v = j.vehicle ? s.vehicles.find(x => x.id === j.vehicle) : null
  if (v?.status === 'broken' || (j.status === 'pending' && j.window_end < s.sim)) return 'problem'
  if (v?.trip && v.job_id === j.id && v.trip.on_time === false && (v.trip.late_min ?? 0) >= 30) return 'problem'
  if (j.status === 'pending') return 'new'
  if (j.status === 'assigned') return 'assigned'
  return 'progress'
}

const placeName = (n: string) => n.replace(/\s*\(.*\)$/, '')

export function OrdersPage({ state, canWrite, newOrder, onNewOrderClose, pasteText, onPasteOpened, onWhatIf, onAssign, onCreate, onReview, onShowVehicle }: {
  state: FleetState
  canWrite: boolean
  newOrder: boolean
  onNewOrderClose: () => void
  pasteText?: string | null        // demo tour: open "From a message" with this sample text
  onPasteOpened?: () => void
  onWhatIf?: (o: { pickup: string; dropoff: string; weight: number; urgent: boolean }) => void
  onAssign: (jid: string, vid?: string) => Promise<boolean>
  onCreate: (o: NewOrder) => Promise<boolean>
  onReview: (a: Approval) => void
  onShowVehicle: (id: string) => void
}) {
  const [board, setBoard] = useState<Board | null>(null)
  const [busy, setBusy] = useState<string | null>(null)

  const load = useCallback(() => {
    api<Board & { ok: boolean }>('/api/orders/board').then(setBoard).catch(() => { /* keep the last board */ })
  }, [])
  useEffect(() => {
    load()
    const t = window.setInterval(load, BOARD_POLL_MS)
    return () => window.clearInterval(t)
  }, [load])

  const live = new Set(state.jobs.map(j => j.id))
  const jobs: Job[] = [...state.jobs, ...(board?.delivered ?? []).filter(j => !live.has(j.id))]
  const byCol = new Map<Col, Job[]>(COLS.map(c => [c.id, []]))
  for (const j of jobs) byCol.get(columnOf(j, state))!.push(j)
  for (const list of byCol.values()) list.sort((a, b) => (a.priority === 'urgent' ? 0 : 1) - (b.priority === 'urgent' ? 0 : 1) || a.window_end - b.window_end)
  const planned = jobs.reduce((sum, j) => sum + (j.price_eur ?? 0), 0)
  const showPrices = jobs.some(j => j.price_eur != null)
  const econ = board?.economics
  const losing = econ ? jobs.filter(j => j.status !== 'delivered' && econ[j.id]?.loses_money).length : 0
  const [quoteOpen, setQuoteOpen] = useState(false)
  const [pasteOpen, setPasteOpen] = useState(false)
  const [pasteInitial, setPasteInitial] = useState('')
  useEffect(() => {
    if (pasteText && canWrite) { setPasteInitial(pasteText); setPasteOpen(true); onPasteOpened?.() }
  }, [pasteText, canWrite])   // eslint-disable-line react-hooks/exhaustive-deps
  const approvalFor = (j: Job) => state.approvals.find(a => `${a.title} ${a.summary}`.includes(j.id) || (j.vehicle && `${a.title} ${a.summary}`.includes(j.vehicle)))

  async function assign(jid: string, vid?: string) {
    setBusy(jid)
    try { if (await onAssign(jid, vid)) load() } finally { setBusy(null) }
  }

  return (
    <div className="flex min-h-0 flex-1 flex-col gap-4">
      <div className="flex flex-wrap items-baseline gap-x-3.5 gap-y-1">
        <h1 className="text-[26px] font-extrabold tracking-[-0.4px]">Orders today</h1>
        <span className="text-[14px] text-muted-ink">{jobs.length} orders{showPrices ? `, ${net(planned)} revenue planned` : ''}</span>
        {losing > 0 && <Badge tone="act">{losing} order{losing > 1 ? 's' : ''} lose{losing > 1 ? '' : 's'} money</Badge>}
        <div className="ml-auto flex gap-2 self-center">
          {canWrite && <Btn size="sm" onClick={() => setPasteOpen(true)}><ClipboardPaste className="mr-1.5 size-4" />From a message</Btn>}
          {econ && <Btn size="sm" onClick={() => setQuoteOpen(true)}><Calculator className="mr-1.5 size-4" />Quote</Btn>}
        </div>
      </div>
      <div className="grid min-h-0 flex-1 gap-3.5 overflow-x-auto max-lg:auto-cols-[260px] max-lg:grid-flow-col lg:grid-cols-5">
        {COLS.map(c => {
          const list = byCol.get(c.id)!
          return (
            <section key={c.id} aria-label={c.title} className="flex min-h-0 flex-col gap-2.5 rounded-[16px] bg-[color-mix(in_srgb,var(--fm-ink)_6%,var(--fm-bg))] p-3">
              <div className="flex items-center gap-2 px-1 pt-0.5">
                <span className="size-[9px] rounded-full" style={{ background: c.dot }} />
                <h2 className="text-[15px] font-extrabold">{c.title}</h2>
                <span className="text-[13px] font-bold text-muted-ink">{list.length}</span>
              </div>
              <div className="scroll-thin -mx-1 flex min-h-0 flex-col gap-2.5 overflow-y-auto px-1 pb-1">
                {list.length === 0 && <p className="px-1 py-3 text-[13px] text-muted-ink">{c.id === 'problem' ? 'No problems.' : 'Nothing here.'}</p>}
                {list.map(j => (
                  <OrderCard key={j.id} j={j} col={c.id} state={state} canWrite={canWrite} busy={busy === j.id}
                    suggestion={board?.suggestions[j.id]} approval={approvalFor(j)} econ={econ?.[j.id]}
                    onAssign={vid => assign(j.id, vid)} onReview={onReview} onShowVehicle={onShowVehicle} />
                ))}
              </div>
            </section>
          )
        })}
      </div>
      {canWrite && <NewOrderDialog open={newOrder} places={board?.places ?? []} onClose={onNewOrderClose}
        onWhatIf={onWhatIf && (o => { onNewOrderClose(); onWhatIf(o) })}
        onCreate={async o => { const ok = await onCreate(o); if (ok) { load(); onNewOrderClose() } return ok }} />}
      {canWrite && pasteOpen && <PasteOrderDialog places={board?.places ?? []} initial={pasteInitial} onClose={() => { setPasteOpen(false); setPasteInitial('') }}
        onCreate={async o => { const ok = await onCreate(o); if (ok) { load(); setPasteOpen(false) } return ok }} />}
      {econ && <QuoteDialog open={quoteOpen} places={board?.places ?? []} canEdit={state.me.role === 'logistics_admin'}
        onClose={() => setQuoteOpen(false)} onSaved={load} />}
    </div>
  )
}

function costTitle(e: Economics) {
  const b = e.breakdown
  return `Price ${net(e.price_eur)} − cost ${eur(e.cost_eur)} = ${eur(e.profit_eur)} (${e.margin_pct}% margin, target ${e.target_margin_pct}%).\n`
    + `${b.vehicle_label}, ${b.km} km${b.empty_km ? ` (${b.empty_km} km empty to the pickup)` : ''}:\n`
    + `${b.energy_unit === 'L' ? 'Fuel' : 'Electricity'} ${eur(b.energy_eur)} · driver ${b.driver_hours} h ${eur(b.driver_eur)} · tolls ${eur(b.tolls_eur)}`
}

function OrderCard({ j, col, state, canWrite, busy, suggestion, approval, econ, onAssign, onReview, onShowVehicle }: {
  j: Job | DeliveredJob
  col: Col
  state: FleetState
  canWrite: boolean
  busy: boolean
  suggestion?: Suggestion
  approval?: Approval
  econ?: Economics
  onAssign: (vid?: string) => void
  onReview: (a: Approval) => void
  onShowVehicle: (id: string) => void
}) {
  const v = j.vehicle ? state.vehicles.find(x => x.id === j.vehicle) : null
  const trip = v && v.job_id === j.id ? v.trip : null
  const [showPhotos, setShowPhotos] = useState(false)
  let when = `By ${j.window_end_str}`
  if (col === 'progress' && trip) when = `Arrives ${trip.eta}${trip.on_time === false ? `, ${trip.late_min} min late` : ', on time'}`
  if (col === 'delivered') when = `Delivered ${(j as DeliveredJob).delivered_str ?? ''}${j.late ? ', late' : ''}`
  if (col === 'problem' && j.status === 'pending') when = `Was due ${j.window_end_str}`

  let meta: { text: string; tone: 'amber' | 'watch' | 'act' | 'plain' } | null = null
  let action: { label: string; primary: boolean; run: () => void } | null = null
  if (col === 'new' || (col === 'problem' && j.status === 'pending')) {
    if (suggestion) {
      meta = { text: `Dina suggests ${suggestion.vehicle} (${suggestion.driver.split(' ')[0]}), ${suggestion.deadhead_km} km away, ETA ${suggestion.eta.slice(-5)}${suggestion.on_time ? '' : ', late'}`,
        tone: col === 'problem' ? 'act' : 'amber' }
      if (canWrite) action = { label: `Assign ${suggestion.vehicle}`, primary: true, run: () => onAssign(suggestion.vehicle) }
    } else meta = { text: j.hold ? 'On hold' : 'No vehicle can take it right now (busy, too small, hours or range)', tone: 'watch' }
  } else if (col === 'problem') {
    meta = { text: v?.status === 'broken' ? `${v.id} broke down${v.fault ? `: ${v.fault}` : ''}.` : `${v?.id} running ${trip?.late_min} min late.`, tone: 'act' }
    if (approval) {
      meta.text += approval.can_decide ? ` Proposed fix: ${approval.options.find(o => o.id === approval.recommended)?.label ?? approval.title}.` : ` ${approval.blocked_reason ?? ''}`
      if (canWrite && approval.can_decide) action = { label: 'Review the fix', primary: true, run: () => onReview(approval) }
    }
  } else if (v) {
    meta = { text: `${v.id} · ${v.driver.split(' ')[0]}${v.fuel_stop ? ', fuel or charge stop planned' : ''}${j.customer_notified ? ', customer told' : ''}`,
      tone: trip?.on_time === false ? 'watch' : 'plain' }
  } else if (col === 'delivered') {
    const p = j.proof
    meta = p ? {
      text: [p.receiver ? `Received by ${p.receiver}` : 'Delivered', p.signed && 'signed', p.photos ? `${p.photos} photo${p.photos === 1 ? '' : 's'}` : '',
        j.vehicle].filter(Boolean).join(', ') + (p.damaged ? `. Damage reported: ${p.note ?? 'no details'}` : ''),
      tone: p.damaged ? 'act' : 'plain',
    } : j.vehicle ? { text: j.vehicle, tone: 'plain' } : null
  }

  const metaCls = { amber: 'text-amber-text', watch: 'text-watch-text', act: 'text-act-text', plain: 'text-[var(--fm-park-text)]' }
  const plan = j.multi_day ? (j.status === 'pending' ? suggestion?.plan : j.plan) ?? null : null

  return (
    <article className={cn('flex flex-col gap-1.5 rounded-[12px] bg-[var(--fm-solid)] p-3 transition-[transform,box-shadow] duration-150 hover:-translate-y-0.5 hover:shadow-[0_2px_4px_rgba(24,25,28,.06),0_10px_24px_rgba(24,25,28,.10)] motion-reduce:transition-none motion-reduce:hover:translate-y-0',
      col === 'problem' ? 'shadow-[inset_0_0_0_2px_var(--fm-act)]' : 'shadow-[inset_0_0_0_1px_var(--fm-line)]')}>
      <div className="flex justify-between gap-2 text-[12px] font-bold text-muted-ink">
        <span>{j.id}</span>
        {j.price_eur != null && <span title={econ ? costTitle(econ) : undefined} className={cn(econ?.loses_money && 'text-act-text')}>{eur(j.price_eur)} <span className="font-medium">{EXCL_VAT}</span></span>}
      </div>
      <div className="text-[15px] leading-snug font-extrabold">{placeName(j.pickup.name)} → {placeName(j.dropoff.name)}</div>
      <div className="text-[13px] text-[var(--fm-park-text)]">{j.cargo} · {j.weight.toLocaleString()} kg{j.customer ? ` · ${j.customer}` : ''}</div>
      <div className="text-[13px] text-[var(--fm-park-text)]">{when}</div>
      {(j.priority === 'urgent' || j.hazmat || j.sample || j.multi_day) && (
        <div className="flex flex-wrap gap-1.5">
          {j.sample && <SampleTag />}
          {j.multi_day && <Badge tone="load" title={`About ${Math.round(j.est_km)} km: more than one 9 h driving day, so it is planned over two days with an 11 h night rest (EU 561/2006).`}>
            <Moon className="mr-1 size-3" />2-day trip</Badge>}
          {j.priority === 'urgent' && <Badge tone="act">Urgent</Badge>}
          {j.hazmat && <Badge tone="watch" title="ADR dangerous goods: needs a trained driver"><AlertTriangle className="mr-1 size-3" />Dangerous goods</Badge>}
        </div>
      )}
      {econ && (econ.loses_money || econ.under_margin) && (
        <div title={costTitle(econ)} className={cn('rounded-[8px] px-2 py-1 text-[13px] font-bold',
          econ.loses_money ? 'bg-act-tint text-act-text' : 'bg-watch-tint text-watch-text')}>
          {econ.loses_money
            ? `This order loses money: ${eur(-econ.profit_eur)} below its cost of ${eur(econ.cost_eur)}`
            : `Low margin: ${econ.margin_pct}% (target ${econ.target_margin_pct}%)`}
        </div>
      )}
      {meta && <div className={cn('text-[13px] font-bold', metaCls[meta.tone])}>{meta.text}</div>}
      {plan && col !== 'delivered' && (
        <div title={planTitle(plan)} className="rounded-[8px] bg-load-tint px-2 py-1 text-[13px] font-bold text-load-text">
          {v?.night_rest && v.job_id === j.id ? `${v.id} is on its 11 h night rest; arrives about ${trip?.eta ?? plan.arrive_str}` : planText(plan)}
        </div>
      )}
      <div className="mt-0.5 flex gap-2">
        {action && (
          <Btn size="sm" tone={action.primary ? 'primary' : 'secondary'} className="min-h-[38px] flex-1" disabled={busy} onClick={action.run}>
            {busy ? 'Assigning…' : action.label}
          </Btn>
        )}
        {v && col !== 'delivered' && <Btn size="sm" className="min-h-[38px]" onClick={() => onShowVehicle(v.id)}>Map</Btn>}
        {canWrite && !!j.photos?.length && (
          <Btn size="sm" className="min-h-[38px]" onClick={() => setShowPhotos(true)}>
            <Camera className="size-4" />Photos ({j.photos.length})</Btn>
        )}
      </div>
      {showPhotos && j.photos && <OrderPhotos orderId={j.id} photos={j.photos} onClose={() => setShowPhotos(false)} />}
    </article>
  )
}

function NewOrderDialog({ open, places, onClose, onCreate, onWhatIf }: {
  open: boolean
  places: { key: string; name: string }[]
  onClose: () => void
  onWhatIf?: (o: { pickup: string; dropoff: string; weight: number; urgent: boolean }) => void
  onCreate: (o: { pickup: string; dropoff: string; weight: number; cargo?: string; priority: string }) => Promise<boolean>
}) {
  const [f, setF] = useState({ pickup: '', dropoff: '', weight: '1000', cargo: '', priority: 'normal' })
  const [busy, setBusy] = useState(false)
  const set = (k: keyof typeof f) => (e: { target: { value: string } }) => setF(x => ({ ...x, [k]: e.target.value }))
  const w = Number(f.weight)
  const valid = f.pickup && f.dropoff && f.pickup !== f.dropoff && w >= 1 && w <= 40000
  const field = 'min-h-11 rounded-[14px] border border-line bg-chip px-3 text-[15px] text-ink outline-none focus-visible:border-amber'
  return (
    <Dialog open={open} onOpenChange={o => { if (!o) onClose() }}>
      <DialogContent className="glass max-w-[520px] rounded-[22px] border-0 p-6 text-ink sm:max-w-[520px]">
        <DialogTitle className="text-[20px] font-extrabold tracking-[-0.3px]">New order</DialogTitle>
        <DialogDescription className="text-[13px] text-muted-ink">It goes into the queue and Dina suggests a vehicle straight away.</DialogDescription>
        <form className="grid grid-cols-2 gap-3" onSubmit={async e => {
          e.preventDefault()
          if (!valid) return
          setBusy(true)
          try {
            if (await onCreate({ pickup: f.pickup, dropoff: f.dropoff, weight: w, cargo: f.cargo.trim() || undefined, priority: f.priority }))
              setF(x => ({ ...x, cargo: '' }))
          } finally { setBusy(false) }
        }}>
          <label className="col-span-2 flex flex-col gap-1 text-[13px] font-bold sm:col-span-1">Pickup
            <select required value={f.pickup} onChange={set('pickup')} className={field}>
              <option value="">Choose…</option>
              {places.map(p => <option key={p.key} value={p.key}>{p.name}</option>)}
            </select>
          </label>
          <label className="col-span-2 flex flex-col gap-1 text-[13px] font-bold sm:col-span-1">Drop-off
            <select required value={f.dropoff} onChange={set('dropoff')} className={field}>
              <option value="">Choose…</option>
              {places.filter(p => p.key !== f.pickup).map(p => <option key={p.key} value={p.key}>{p.name}</option>)}
            </select>
          </label>
          <label className="flex flex-col gap-1 text-[13px] font-bold">Weight (kg)
            <input type="number" min={1} max={40000} required value={f.weight} onChange={set('weight')} className={field} />
          </label>
          <label className="flex flex-col gap-1 text-[13px] font-bold">Priority
            <select value={f.priority} onChange={set('priority')} className={field}>
              <option value="normal">Normal</option>
              <option value="urgent">Urgent</option>
            </select>
          </label>
          <label className="col-span-2 flex flex-col gap-1 text-[13px] font-bold">Cargo (optional)
            <input value={f.cargo} maxLength={80} onChange={set('cargo')} placeholder="e.g. 12 pallets of timber" className={field} />
          </label>
          {onWhatIf && (
            <Btn type="button" size="lg" className="col-span-2 sm:col-span-1" disabled={!valid}
              onClick={() => onWhatIf({ pickup: f.pickup, dropoff: f.dropoff, weight: w, urgent: f.priority === 'urgent' })}>
              Check the impact first
            </Btn>
          )}
          <Btn tone="primary" size="lg" type="submit" className={cn('col-span-2', onWhatIf && 'sm:col-span-1')} disabled={busy || !valid}>
            {busy ? 'Creating…' : 'Create order'}
          </Btn>
        </form>
      </DialogContent>
    </Dialog>
  )
}

interface QuoteResult extends CostBreakdown { margin_pct: number; urgent_surcharge_pct: number; price_eur: number; profit_eur: number }
type Rates = Record<string, number>

/** Quote calculator plus the company's pricing settings (company admin only; the guest view sees no money). */
function QuoteDialog({ open, places, canEdit, onClose, onSaved }: {
  open: boolean
  places: { key: string; name: string }[]
  canEdit: boolean
  onClose: () => void
  onSaved: () => void
}) {
  const [f, setF] = useState({ pickup: 'RIGA_DEPOT', dropoff: 'JELGAVA', weight: '5000', urgent: false })
  const [q, setQ] = useState<QuoteResult | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const [rates, setRates] = useState<Rates | null>(null)
  const [draft, setDraft] = useState<Record<string, string>>({})
  const [saving, setSaving] = useState(false)
  const [saved, setSaved] = useState(false)
  const w = Number(f.weight)

  useEffect(() => {
    if (!open) return
    api<{ settings: Rates }>('/api/settings').then(d => {
      setRates(d.settings)
      setDraft(Object.fromEntries(RATE_FIELDS.map(r => [r.key, String(d.settings[r.key] ?? '')])))
    }).catch(() => { /* the quote still works with the saved rates */ })
  }, [open])

  const valid = f.pickup && f.dropoff && f.pickup !== f.dropoff && w >= 1 && w <= 40000
  useEffect(() => {
    if (!open || !valid) return
    const p = new URLSearchParams({ pickup: f.pickup, dropoff: f.dropoff, weight: String(Math.round(w)), urgent: String(f.urgent) })
    let live = true
    api<{ quote: QuoteResult }>(`/api/quote?${p}`).then(d => { if (live) { setQ(d.quote); setErr(null) } })
      .catch(e => { if (live) setErr(e instanceof Error ? e.message : String(e)) })
    return () => { live = false }
  }, [open, valid, f.pickup, f.dropoff, f.urgent, w, rates])

  const changed = rates ? RATE_FIELDS.filter(r => draft[r.key] !== '' && Number(draft[r.key]) !== rates[r.key]) : []
  async function save() {
    setSaving(true)
    try {
      const body = Object.fromEntries(changed.map(r => [r.key, Number(draft[r.key])]))
      const d = await api<{ settings: Rates }>('/api/settings', body)
      setRates(d.settings)
      setSaved(true)
      window.setTimeout(() => setSaved(false), 2000)
      onSaved()
    } catch (e) { setErr(e instanceof Error ? e.message : String(e)) }
    finally { setSaving(false) }
  }

  const field = 'min-h-10 rounded-[12px] border border-line bg-chip px-3 text-[14px] text-ink outline-none focus-visible:border-amber disabled:opacity-70'
  const row = (label: string, value: string, strong = false) => (
    <div className={cn('flex justify-between gap-3 text-[14px]', strong && 'border-t border-line pt-1.5 font-extrabold')}>
      <span className={strong ? '' : 'text-[var(--fm-park-text)]'}>{label}</span><span>{value}</span>
    </div>
  )
  return (
    <Dialog open={open} onOpenChange={o => { if (!o) onClose() }}>
      <DialogContent className="glass max-h-[92vh] max-w-[620px] overflow-y-auto rounded-[22px] border-0 p-6 text-ink sm:max-w-[620px]">
        <DialogTitle className="text-[20px] font-extrabold tracking-[-0.3px]">Quote</DialogTitle>
        <DialogDescription className="text-[13px] text-muted-ink">
          Fuel or electricity, driver time and tolls for the smallest vehicle that fits, plus your margin. Only you see prices and these rates.
        </DialogDescription>
        <div className="grid grid-cols-2 gap-3">
          <label className="flex flex-col gap-1 text-[13px] font-bold">Pickup
            <select value={f.pickup} onChange={e => setF(x => ({ ...x, pickup: e.target.value }))} className={field}>
              {places.map(p => <option key={p.key} value={p.key}>{p.name}</option>)}
            </select>
          </label>
          <label className="flex flex-col gap-1 text-[13px] font-bold">Drop-off
            <select value={f.dropoff} onChange={e => setF(x => ({ ...x, dropoff: e.target.value }))} className={field}>
              {places.filter(p => p.key !== f.pickup).map(p => <option key={p.key} value={p.key}>{p.name}</option>)}
            </select>
          </label>
          <label className="flex flex-col gap-1 text-[13px] font-bold">Weight (kg)
            <input type="number" min={1} max={40000} value={f.weight} onChange={e => setF(x => ({ ...x, weight: e.target.value }))} className={field} />
          </label>
          <label className="flex items-end gap-2 pb-2 text-[14px] font-bold">
            <input type="checkbox" checked={f.urgent} onChange={e => setF(x => ({ ...x, urgent: e.target.checked }))} className="size-5 accent-[var(--fm-amber)]" />
            Urgent (+20%)
          </label>
        </div>
        {err && <p className="text-[13px] font-bold text-act-text">{err}</p>}
        {q && valid && (
          <section aria-label="Quote result" className="flex flex-col gap-1.5 rounded-[14px] bg-[var(--fm-solid)] p-4">
            <div className="flex items-baseline justify-between gap-3">
              <span className="text-[14px] text-muted-ink">{q.vehicle_label} · {q.km} km · {q.driver_hours} h</span>
              <span className="text-[26px] font-extrabold tracking-[-0.4px]">{eur(q.price_eur)} <span className="text-[13px] font-medium text-muted-ink">{EXCL_VAT}</span></span>
            </div>
            {row(q.energy_unit === 'L' ? 'Fuel' : 'Electricity', eur(q.energy_eur))}
            {row('Driver time', eur(q.driver_eur))}
            {row('Tolls', eur(q.tolls_eur))}
            {row('Cost', eur(q.cost_eur), true)}
            {row(`Profit (${q.margin_pct}% margin${q.urgent_surcharge_pct ? ' + urgent' : ''})`, net(q.profit_eur))}
            <p className="text-[12px] text-muted-ink">The empty drive to the pickup isn’t included: it depends on which vehicle takes the order. The orders board counts it once a vehicle is chosen.</p>
          </section>
        )}
        <section aria-label="Pricing settings" className="flex flex-col gap-2">
          <h3 className="text-[15px] font-extrabold">Pricing settings{!canEdit && <span className="ml-2 text-[12px] font-bold text-muted-ink">read only</span>}</h3>
          <div className="grid grid-cols-2 gap-2.5 sm:grid-cols-3">
            {RATE_FIELDS.map(r => (
              <label key={r.key} className="flex flex-col gap-1 text-[12px] font-bold">{r.label}
                <input type="number" step={r.step} min={0} disabled={!canEdit} value={draft[r.key] ?? ''}
                  onChange={e => setDraft(d => ({ ...d, [r.key]: e.target.value }))} className={field} />
              </label>
            ))}
          </div>
          <p className="text-[12px] text-muted-ink">Starting values are estimates for a Latvian carrier. Put in your own.</p>
          {canEdit && (
            <Btn tone="primary" disabled={saving || changed.length === 0} onClick={save}>
              {saving ? 'Saving…' : saved ? 'Saved' : changed.length ? `Save ${changed.length} change${changed.length > 1 ? 's' : ''}` : 'No changes'}
            </Btn>
          )}
        </section>
      </DialogContent>
    </Dialog>
  )
}

interface Draft {
  pickup: { key: string; name: string; said: string; check: boolean } | null
  dropoff: { key: string; name: string; said: string; check: boolean } | null
  weight: number | null; weight_estimated: boolean; cargo: string; urgent: boolean; deadline: string | null
  customer: string | null; found: string[]; missing: string[]; ready: boolean; check: string[]
  suggestions: { field: 'pickup' | 'dropoff' | 'weight' | 'cargo' | 'deadline' | 'customer'; value: string | number; label: string; quote: string }[]
}
const FIELD_NAMES = { pickup: 'Pickup', dropoff: 'Drop-off', weight: 'Weight', cargo: 'Cargo', deadline: 'Deadline', customer: 'Customer' }

/** Orders from pasted text: read an email or message (simple rules on the server; Claude only suggests what they
 *  couldn't read, if it is on), check the draft, then Create order. Nothing is created before that button. */
function PasteOrderDialog({ places, initial, onClose, onCreate }: {
  places: { key: string; name: string }[]
  initial?: string
  onClose: () => void
  onCreate: (o: NewOrder) => Promise<boolean>
}) {
  const [text, setText] = useState(initial ?? '')
  const [draft, setDraft] = useState<Draft | null>(null)
  const [f, setF] = useState({ pickup: '', dropoff: '', weight: '', cargo: '', urgent: false, deadline: '', customer: '' })
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState<string | null>(null)

  async function read() {
    setBusy(true)
    setErr(null)
    try {
      const d = (await api<{ draft: Draft }>('/api/orders/parse', { text })).draft
      setDraft(d)
      setF({ pickup: d.pickup?.key ?? '', dropoff: d.dropoff?.key ?? '', weight: d.weight ? String(d.weight) : '',
        cargo: d.cargo === 'general cargo' ? '' : d.cargo, urgent: d.urgent, deadline: d.deadline ?? '', customer: d.customer ?? '' })
    } catch (e) { setErr(e instanceof Error ? e.message : String(e)) }
    finally { setBusy(false) }
  }

  const w = Number(f.weight)
  const valid = f.pickup && f.dropoff && f.pickup !== f.dropoff && w >= 1 && w <= 40000 && (!f.deadline || /^\d{1,2}:\d{2}$/.test(f.deadline))
  const field = 'min-h-10 rounded-[12px] border border-line bg-chip px-3 text-[14px] text-ink outline-none focus-visible:border-amber'
  const flag = (k: string) => draft?.check.includes(k) ? 'border-watch' : ''
  return (
    <Dialog open onOpenChange={o => { if (!o) onClose() }}>
      <DialogContent className="glass max-h-[92vh] max-w-[620px] overflow-y-auto rounded-[22px] border-0 p-6 text-ink sm:max-w-[620px]">
        <DialogTitle className="text-[20px] font-extrabold tracking-[-0.3px]">Order from a message</DialogTitle>
        <DialogDescription className="text-[13px] text-muted-ink">
          Paste an email or chat message (English, Latvian or Russian). FleetMind fills in a draft; nothing is created until you press Create order.
        </DialogDescription>
        <textarea value={text} onChange={e => { setText(e.target.value); setDraft(null) }} rows={draft ? 4 : 8} maxLength={5000}
          aria-label="Message" placeholder={'e.g. "Hi, we need 12 t of timber from the Freeport of Riga to Valmiera by 15:00. SIA Baltic Wood"'}
          className="rounded-[14px] border border-line bg-chip p-3 text-[14px] outline-none focus-visible:border-amber" />
        {!draft && <Btn tone="primary" disabled={busy || text.trim().length < 10} onClick={read}>{busy ? 'Reading…' : 'Read it'}</Btn>}
        {err && <p className="text-[13px] font-bold text-act-text">{err}</p>}
        {draft && <>
          <section aria-label="What FleetMind read" className="rounded-[14px] bg-[var(--fm-solid)] p-3 text-[13px] leading-[1.55]">
            {draft.found.length > 0 && <ul className="list-disc pl-5">{draft.found.map(x => <li key={x}>{x}</li>)}</ul>}
            {draft.missing.length > 0 && <p className="mt-1 font-bold text-watch-text">{draft.suggestions.length > 0 ? 'Not clear' : 'Not in the message'}: {draft.missing.join(', ')}. Fill it in below.</p>}
          </section>
          {draft.suggestions.length > 0 && (
            <section aria-label="AI suggestions" className="flex flex-col gap-2 rounded-[14px] border border-line p-3 text-[13px]">
              <p className="font-bold">AI suggestions. Check each one against the message.</p>
              {draft.suggestions.map(s => {
                const used = f[s.field] === String(s.value)
                return (
                  <div key={s.field} className="flex items-center justify-between gap-3">
                    <span className="min-w-0 break-words"><b>{FIELD_NAMES[s.field]}: {s.label}</b>
                      <span className="block text-muted-ink">“{s.quote}”</span></span>
                    <Btn type="button" disabled={used} aria-label={`Use ${FIELD_NAMES[s.field]}: ${s.label}`}
                      onClick={() => setF(x => ({ ...x, [s.field]: String(s.value) }))}>{used ? 'Used' : 'Use'}</Btn>
                  </div>
                )
              })}
            </section>
          )}
          <form className="grid grid-cols-2 gap-3" onSubmit={async e => {
            e.preventDefault()
            if (!valid) return
            setBusy(true)
            try {
              await onCreate({ pickup: f.pickup, dropoff: f.dropoff, weight: w, cargo: f.cargo.trim() || undefined,
                priority: f.urgent ? 'urgent' : 'normal', deadline: f.deadline || undefined, customer: f.customer.trim() || undefined })
            } finally { setBusy(false) }
          }}>
            <label className="flex flex-col gap-1 text-[13px] font-bold">Pickup
              <select required value={f.pickup} onChange={e => setF(x => ({ ...x, pickup: e.target.value }))} className={cn(field, flag('pickup'))}>
                <option value="">Choose…</option>
                {places.map(p => <option key={p.key} value={p.key}>{p.name}</option>)}
              </select>
            </label>
            <label className="flex flex-col gap-1 text-[13px] font-bold">Drop-off
              <select required value={f.dropoff} onChange={e => setF(x => ({ ...x, dropoff: e.target.value }))} className={cn(field, flag('dropoff'))}>
                <option value="">Choose…</option>
                {places.filter(p => p.key !== f.pickup).map(p => <option key={p.key} value={p.key}>{p.name}</option>)}
              </select>
            </label>
            <label className="flex flex-col gap-1 text-[13px] font-bold">Weight (kg){draft.weight_estimated && <span className="font-normal text-watch-text"> estimated</span>}
              <input type="number" min={1} max={40000} required value={f.weight} onChange={e => setF(x => ({ ...x, weight: e.target.value }))} className={cn(field, flag('weight'))} />
            </label>
            <label className="flex flex-col gap-1 text-[13px] font-bold">Cargo
              <input value={f.cargo} maxLength={80} onChange={e => setF(x => ({ ...x, cargo: e.target.value }))} placeholder="general cargo" className={field} />
            </label>
            <label className="flex flex-col gap-1 text-[13px] font-bold">Deadline (HH:MM)
              <input value={f.deadline} maxLength={5} onChange={e => setF(x => ({ ...x, deadline: e.target.value }))} placeholder="usual window" className={field} />
            </label>
            <label className="flex flex-col gap-1 text-[13px] font-bold">Customer
              <input value={f.customer} maxLength={80} onChange={e => setF(x => ({ ...x, customer: e.target.value }))} className={field} />
            </label>
            <label className="col-span-2 flex items-center gap-2 text-[14px] font-bold">
              <input type="checkbox" checked={f.urgent} onChange={e => setF(x => ({ ...x, urgent: e.target.checked }))} className="size-5 accent-[var(--fm-amber)]" />Urgent
            </label>
            <Btn type="button" className="col-span-2 sm:col-span-1" onClick={() => setDraft(null)}>Read again</Btn>
            <Btn tone="primary" type="submit" className="col-span-2 sm:col-span-1" disabled={busy || !valid}>{busy ? 'Creating…' : 'Create order'}</Btn>
          </form>
        </>}
      </DialogContent>
    </Dialog>
  )
}
