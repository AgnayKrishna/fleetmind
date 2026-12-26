// Orders board (design/reference/orders.reference.html): New, Assigned, In progress, Delivered, Problem.
// New cards show the rules engine's suggestion with a one-click amber Assign. Problem cards get a
// 2px red border and the proposed fix. Prices only reach the company admin (the server strips them).
import { useCallback, useEffect, useState } from 'react'
import { AlertTriangle, Calculator, Camera, ClipboardPaste, Moon } from 'lucide-react'
import { num, t, tr } from '@/i18n'
import { Dialog, DialogContent, DialogDescription, DialogTitle } from '@/components/ui/dialog'
import { api } from '@/lib/api'
import { eur, net, RATE_FIELDS } from '@/lib/fleet'
import type { Approval, FleetState, Job, TripPlan } from '@/lib/types'
import { cn } from '@/lib/utils'
import { Badge, Btn, SampleTag } from '@/components/fm'
import { AddAddress, type Place } from '@/components/CustomerPlaces'
import { OrderPhotos } from '@/components/OrderPhotos'

export interface NewOrder { pickup: string; dropoff: string; weight: number; cargo?: string; priority: string; deadline?: string; customer?: string }

export interface Suggestion { vehicle: string; type: string; driver: string; deadhead_km: number; eta: string; on_time: boolean; energy_cost_eur?: number; plan?: TripPlan | null }

/** "2-day trip: night rest 11 h from Day 1 19:40, about 120 km after Port of Liepaja; arrives Day 2 10:05". */
function planText(p: TripPlan) {
  const rest = p.rest_start_str ? t.orders.planRest(Math.round((p.rest_min ?? 660) / 60), tr(p.rest_start_str), tr(p.rest_where ?? '')) : ''
  return t.orders.plan(rest, tr(p.arrive_str))
}
const planTitle = (p: TripPlan) => `${t.orders.planTitle(num(p.drive_h), p.kmh, p.breaks)} ${tr(p.rule)}.`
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
  places: Place[]; depot?: string | null       // depot: the company's own, where a quote starts
  suggestions: Record<string, Suggestion>; delivered: DeliveredJob[]
  economics?: Record<string, Economics>; target_margin_pct?: number
}

type Col = 'new' | 'assigned' | 'progress' | 'delivered' | 'problem'
const COLS: { id: Col; dot: string }[] = [       // the titles are in t.orders.col
  { id: 'new', dot: 'var(--fm-ink)' },
  { id: 'assigned', dot: 'var(--fm-load)' },
  { id: 'progress', dot: 'var(--fm-good)' },
  { id: 'delivered', dot: 'var(--fm-park-dot)' },
  { id: 'problem', dot: 'var(--fm-act)' },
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

/** HH:MM or empty (the usual time window); the server checks it again. */
const deadlineOk = (v: string) => !v.trim() || /^\d{1,2}:\d{2}$/.test(v.trim())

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

  const load = useCallback(() =>
    api<Board & { ok: boolean }>('/api/orders/board').then(setBoard).catch(() => { /* keep the last board */ }), [])
  useEffect(() => {
    load()
    const timer = window.setInterval(load, BOARD_POLL_MS)
    return () => window.clearInterval(timer)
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
        <h1 className="text-[26px] font-extrabold tracking-[-0.4px]">{t.orders.title}</h1>
        <span className="text-[14px] text-muted-ink">{t.common.orders(jobs.length)}{showPrices ? `, ${t.orders.revenue(net(planned))}` : ''}</span>
        {losing > 0 && <Badge tone="act">{t.orders.losing(losing)}</Badge>}
        <div className="ml-auto flex flex-wrap gap-2 self-center">
          {canWrite && <Btn size="sm" onClick={() => setPasteOpen(true)}><ClipboardPaste className="mr-1.5 size-4" />{t.orders.fromMessage}</Btn>}
          {econ && <Btn size="sm" onClick={() => setQuoteOpen(true)}><Calculator className="mr-1.5 size-4" />{t.orders.quote}</Btn>}
        </div>
      </div>
      <div className="grid min-h-0 flex-1 gap-3.5 overflow-x-auto max-lg:auto-cols-[260px] max-lg:grid-flow-col lg:grid-cols-5">
        {COLS.map(c => {
          const list = byCol.get(c.id)!
          return (
            <section key={c.id} aria-label={t.orders.col[c.id]} className="flex min-h-0 flex-col gap-2.5 rounded-[16px] bg-[color-mix(in_srgb,var(--fm-ink)_6%,var(--fm-bg))] p-3">
              <div className="flex items-center gap-2 px-1 pt-0.5">
                <span className="size-[9px] rounded-full" style={{ background: c.dot }} />
                <h2 className="text-[15px] font-extrabold">{t.orders.col[c.id]}</h2>
                <span className="text-[13px] font-bold text-muted-ink">{list.length}</span>
              </div>
              <div tabIndex={0} role="group" aria-label={t.orders.col[c.id]} className="scroll-thin -mx-1 flex min-h-0 flex-col gap-2.5 overflow-y-auto px-1 pb-1">
                {list.length === 0 && <p className="px-1 py-3 text-[13px] text-muted-ink">{c.id === 'problem' ? t.orders.noProblems : t.orders.nothing}</p>}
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
      {canWrite && <NewOrderDialog open={newOrder} places={board?.places ?? []} reload={load} onClose={onNewOrderClose}
        onWhatIf={onWhatIf && (o => { onNewOrderClose(); onWhatIf(o) })}
        onCreate={async o => { const ok = await onCreate(o); if (ok) { load(); onNewOrderClose() } return ok }} />}
      {canWrite && pasteOpen && <PasteOrderDialog places={board?.places ?? []} reload={load} initial={pasteInitial} onClose={() => { setPasteOpen(false); setPasteInitial('') }}
        onCreate={async o => { const ok = await onCreate(o); if (ok) { load(); setPasteOpen(false) } return ok }} />}
      {econ && quoteOpen && <QuoteDialog places={board?.places ?? []} depot={board?.depot ?? ''} live={state.company?.mode === 'live'}
        reload={load} canEdit={state.me.role === 'logistics_admin'}
        onClose={() => setQuoteOpen(false)} onSaved={load} />}
    </div>
  )
}

function costTitle(e: Economics) {
  const b = e.breakdown, o = t.orders
  return `${o.costLine(net(e.price_eur), eur(e.cost_eur), eur(e.profit_eur), num(e.margin_pct), num(e.target_margin_pct))}\n`
    + `${o.costVehicle(tr(b.vehicle_label), num(b.km))}${b.empty_km ? ` (${o.costEmpty(num(b.empty_km))})` : ''}:\n`
    + `${b.energy_unit === 'L' ? o.fuel : o.electricity} ${eur(b.energy_eur)} · ${o.costDriver(num(b.driver_hours), eur(b.driver_eur))} · ${o.costTolls(eur(b.tolls_eur))}`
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
  const o = t.orders
  let when = o.by(tr(j.window_end_str))
  if (col === 'progress' && trip) when = o.arrives(tr(trip.eta), trip.on_time === false ? t.common.minLate(trip.late_min ?? 0) : t.common.onTime)
  if (col === 'delivered') when = `${o.delivered(tr((j as DeliveredJob).delivered_str ?? ''))}${j.late ? `, ${o.late}` : ''}`
  if (col === 'problem' && j.status === 'pending') when = o.wasDue(tr(j.window_end_str))

  let meta: { text: string; tone: 'amber' | 'watch' | 'act' | 'plain' } | null = null
  let action: { label: string; primary: boolean; run: () => void } | null = null
  if (col === 'new' || (col === 'problem' && j.status === 'pending')) {
    if (suggestion) {
      meta = { text: `${o.suggests(suggestion.vehicle, suggestion.driver.split(' ')[0], suggestion.deadhead_km, suggestion.eta.slice(-5))}${suggestion.on_time ? '' : `, ${o.late}`}`,
        tone: col === 'problem' ? 'act' : 'amber' }
      if (canWrite) action = { label: o.assignTo(suggestion.vehicle), primary: true, run: () => onAssign(suggestion.vehicle) }
    } else meta = { text: j.hold ? o.onHold : o.noVehicle, tone: 'watch' }
  } else if (col === 'problem') {
    meta = { text: v?.status === 'broken' ? `${t.map.brokeDown(v.id)}${v.fault ? `: ${tr(v.fault)}` : ''}.` : `${t.map.runningLate(v?.id ?? '', trip?.late_min ?? 0)}.`, tone: 'act' }
    if (approval) {
      meta.text += approval.can_decide ? ` ${o.proposedFix(tr(approval.options.find(x => x.id === approval.recommended)?.label ?? approval.title))}` : ` ${tr(approval.blocked_reason ?? '')}`
      if (canWrite && approval.can_decide) action = { label: o.reviewFix, primary: true, run: () => onReview(approval) }
    }
  } else if (v) {
    meta = { text: `${v.id} · ${v.driver.split(' ')[0]}${v.fuel_stop ? `, ${o.stopPlanned}` : ''}${j.customer_notified ? `, ${o.customerTold}` : ''}`,
      tone: trip?.on_time === false ? 'watch' : 'plain' }
  } else if (col === 'delivered') {
    const p = j.proof
    meta = p ? {
      text: [p.receiver ? o.receivedBy(p.receiver) : t.common.order.delivered, p.signed && o.signed, p.photos ? o.photos(p.photos) : '',
        j.vehicle].filter(Boolean).join(', ') + (p.damaged ? `. ${o.damage(p.note ?? o.noDetails)}` : ''),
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
        {j.price_eur != null && <span title={econ ? costTitle(econ) : undefined} className={cn(econ?.loses_money && 'text-act-text')}>{eur(j.price_eur)} <span className="font-medium">{t.common.exclVat}</span></span>}
      </div>
      <div className="text-[15px] leading-snug font-extrabold">{placeName(j.pickup.name)} → {placeName(j.dropoff.name)}</div>
      <div className="text-[13px] text-[var(--fm-park-text)]">{j.cargo === 'general cargo' ? o.generalCargo : j.cargo} · {num(j.weight)} {t.common.kg}{j.customer ? ` · ${j.customer}` : ''}</div>
      <div className="text-[13px] text-[var(--fm-park-text)]">{when}</div>
      {(j.priority === 'urgent' || j.hazmat || j.sample || j.multi_day) && (
        <div className="flex flex-wrap gap-1.5">
          {j.sample && <SampleTag />}
          {j.multi_day && <Badge tone="load" title={o.twoDaysTitle(num(Math.round(j.est_km)))}>
            <Moon className="mr-1 size-3" />{o.twoDays}</Badge>}
          {j.priority === 'urgent' && <Badge tone="act">{o.urgent}</Badge>}
          {j.hazmat && <Badge tone="watch" title={o.hazmatTitle}><AlertTriangle className="mr-1 size-3" />{o.hazmat}</Badge>}
        </div>
      )}
      {econ && (econ.loses_money || econ.under_margin) && (
        <div title={costTitle(econ)} className={cn('rounded-[8px] px-2 py-1 text-[13px] font-bold',
          econ.loses_money ? 'bg-act-tint text-act-text' : 'bg-watch-tint text-watch-text')}>
          {econ.loses_money
            ? o.losesMoney(eur(-econ.profit_eur), eur(econ.cost_eur))
            : o.lowMargin(num(econ.margin_pct), num(econ.target_margin_pct))}
        </div>
      )}
      {meta && <div className={cn('text-[13px] font-bold', metaCls[meta.tone])}>{meta.text}</div>}
      {plan && col !== 'delivered' && (
        <div title={planTitle(plan)} className="rounded-[8px] bg-load-tint px-2 py-1 text-[13px] font-bold text-load-text">
          {v?.night_rest && v.job_id === j.id ? o.nightRestNow(v.id, tr(trip?.eta ?? plan.arrive_str)) : planText(plan)}
        </div>
      )}
      <div className="mt-0.5 flex flex-wrap gap-2">
        {action && (
          <Btn size="sm" tone={action.primary ? 'primary' : 'secondary'} className="min-h-[38px] flex-1" disabled={busy} onClick={action.run}>
            {busy ? o.assigning : action.label}
          </Btn>
        )}
        {v && col !== 'delivered' && <Btn size="sm" className="min-h-[38px]" onClick={() => onShowVehicle(v.id)}>{o.map}</Btn>}
        {canWrite && !!j.photos?.length && (
          <Btn size="sm" className="min-h-[38px]" onClick={() => setShowPhotos(true)}>
            <Camera className="size-4" />{o.photosN(j.photos.length)}</Btn>
        )}
      </div>
      {showPhotos && j.photos && <OrderPhotos orderId={j.id} photos={j.photos} onClose={() => setShowPhotos(false)} />}
    </article>
  )
}

function NewOrderDialog({ open, places, reload, onClose, onCreate, onWhatIf }: {
  open: boolean
  places: Place[]
  reload: () => Promise<void>
  onClose: () => void
  onWhatIf?: (o: { pickup: string; dropoff: string; weight: number; urgent: boolean }) => void
  onCreate: (o: NewOrder) => Promise<boolean>
}) {
  const [f, setF] = useState({ pickup: '', dropoff: '', weight: '1000', cargo: '', priority: 'normal', deadline: '', customer: '' })
  const [busy, setBusy] = useState(false)
  const set = (k: keyof typeof f) => (e: { target: { value: string } }) => setF(x => ({ ...x, [k]: e.target.value }))
  const w = Number(f.weight)
  const valid = f.pickup && f.dropoff && f.pickup !== f.dropoff && w >= 1 && w <= 40000 && deadlineOk(f.deadline)
  const field = 'min-h-11 rounded-[14px] border border-line bg-chip px-3 text-[15px] text-ink outline-none focus-visible:border-amber'
  return (
    <Dialog open={open} onOpenChange={o => { if (!o) onClose() }}>
      <DialogContent className="glass max-h-[92vh] max-w-[520px] overflow-y-auto rounded-[22px] border-0 p-6 text-ink sm:max-w-[520px]">
        <DialogTitle className="text-[20px] font-extrabold tracking-[-0.3px]">{t.orders.newOrder}</DialogTitle>
        <DialogDescription className="text-[13px] text-muted-ink">{t.orders.newOrderHelp}</DialogDescription>
        <form className="grid grid-cols-2 gap-3" onSubmit={async e => {
          e.preventDefault()
          if (!valid) return
          setBusy(true)
          try {
            if (await onCreate({ pickup: f.pickup, dropoff: f.dropoff, weight: w, cargo: f.cargo.trim() || undefined, priority: f.priority,
              deadline: f.deadline.trim() || undefined, customer: f.customer.trim() || undefined }))
              setF(x => ({ ...x, cargo: '', deadline: '', customer: '' }))      // the next order may be for somebody else
          } finally { setBusy(false) }
        }}>
          <label className="col-span-2 flex flex-col gap-1 text-[13px] font-bold sm:col-span-1">{t.orders.pickup}
            <select required value={f.pickup} onChange={set('pickup')} className={field}>
              <option value="">{t.common.choose}</option>
              {places.map(p => <option key={p.key} value={p.key}>{p.name}</option>)}
            </select>
          </label>
          <label className="col-span-2 flex flex-col gap-1 text-[13px] font-bold sm:col-span-1">{t.orders.dropoff}
            <select required value={f.dropoff} onChange={set('dropoff')} className={field}>
              <option value="">{t.common.choose}</option>
              {places.filter(p => p.key !== f.pickup).map(p => <option key={p.key} value={p.key}>{p.name}</option>)}
            </select>
          </label>
          <AddAddress places={places} start={f.pickup ? 'dropoff' : 'pickup'} reload={reload} className="col-span-2" onUse={(end, key) => setF(x => ({ ...x, [end]: key }))} />
          <label className="flex flex-col gap-1 text-[13px] font-bold">{t.orders.weightKg}
            <input type="number" min={1} max={40000} required value={f.weight} onChange={set('weight')} className={field} />
          </label>
          <label className="flex flex-col gap-1 text-[13px] font-bold">{t.orders.priority}
            <select value={f.priority} onChange={set('priority')} className={field}>
              <option value="normal">{t.orders.normal}</option>
              <option value="urgent">{t.orders.urgent}</option>
            </select>
          </label>
          <label className="col-span-2 flex flex-col gap-1 text-[13px] font-bold">{t.orders.cargoOptional}
            <input value={f.cargo} maxLength={80} onChange={set('cargo')} placeholder={t.orders.cargoExample} className={field} />
          </label>
          <label className="col-span-2 flex flex-col gap-1 text-[13px] font-bold sm:col-span-1">{t.orders.customerOptional}
            <input value={f.customer} maxLength={80} onChange={set('customer')} className={field} />
          </label>
          <label className="col-span-2 flex flex-col gap-1 text-[13px] font-bold sm:col-span-1">{t.orders.deadlineHm}
            <input value={f.deadline} maxLength={5} onChange={set('deadline')} placeholder={t.orders.usualWindow} aria-invalid={!deadlineOk(f.deadline)}
              className={cn(field, !deadlineOk(f.deadline) && 'border-watch')} />
          </label>
          {onWhatIf && (
            <Btn type="button" size="lg" className="col-span-2 py-2 whitespace-normal sm:col-span-1" disabled={!valid}
              onClick={() => onWhatIf({ pickup: f.pickup, dropoff: f.dropoff, weight: w, urgent: f.priority === 'urgent' })}>
              {t.orders.checkImpact}
            </Btn>
          )}
          <Btn tone="primary" size="lg" type="submit" className={cn('col-span-2', onWhatIf && 'sm:col-span-1')} disabled={busy || !valid}>
            {busy ? t.orders.creating : t.orders.create}
          </Btn>
        </form>
      </DialogContent>
    </Dialog>
  )
}

interface QuoteResult extends CostBreakdown { margin_pct: number; urgent_surcharge_pct: number; price_eur: number; profit_eur: number }
type Rates = Record<string, number>

/** Quote calculator plus the company's pricing settings (company admin only; the guest view sees no money). */
function QuoteDialog({ places, depot, live, reload, canEdit, onClose, onSaved }: {
  places: Place[]
  depot: string
  live: boolean
  reload: () => Promise<void>
  canEdit: boolean
  onClose: () => void
  onSaved: () => void
}) {
  const [f, setF] = useState({ pickup: depot, dropoff: live ? '' : 'JELGAVA', weight: '5000', urgent: false })
  const [q, setQ] = useState<QuoteResult | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const [rates, setRates] = useState<Rates | null>(null)
  const [draft, setDraft] = useState<Record<string, string>>({})
  const [saving, setSaving] = useState(false)
  const [saved, setSaved] = useState(false)
  const w = Number(f.weight)

  useEffect(() => {
    api<{ settings: Rates }>('/api/settings').then(d => {
      setRates(d.settings)
      setDraft(Object.fromEntries(RATE_FIELDS.map(r => [r.key, String(d.settings[r.key] ?? '')])))
    }).catch(() => { /* the quote still works with the saved rates */ })
  }, [])

  const valid = f.pickup && f.dropoff && f.pickup !== f.dropoff && w >= 1 && w <= 40000
  useEffect(() => {
    if (!valid) return
    const p = new URLSearchParams({ pickup: f.pickup, dropoff: f.dropoff, weight: String(Math.round(w)), urgent: String(f.urgent) })
    let live = true
    api<{ quote: QuoteResult }>(`/api/quote?${p}`).then(d => { if (live) { setQ(d.quote); setErr(null) } })
      .catch(e => { if (live) setErr(e instanceof Error ? e.message : String(e)) })
    return () => { live = false }
  }, [valid, f.pickup, f.dropoff, f.urgent, w, rates])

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
    <Dialog open onOpenChange={o => { if (!o) onClose() }}>
      <DialogContent className="glass max-h-[92vh] max-w-[620px] overflow-y-auto rounded-[22px] border-0 p-6 text-ink sm:max-w-[620px]">
        <DialogTitle className="text-[20px] font-extrabold tracking-[-0.3px]">{t.orders.quote}</DialogTitle>
        <DialogDescription className="text-[13px] text-muted-ink">
          {t.orders.quoteHelp}
        </DialogDescription>
        <div className="grid grid-cols-2 gap-3">
          <label className="flex flex-col gap-1 text-[13px] font-bold">{t.orders.pickup}
            <select value={f.pickup} onChange={e => setF(x => ({ ...x, pickup: e.target.value }))} className={field}>
              <option value="">{t.common.choose}</option>
              {places.map(p => <option key={p.key} value={p.key}>{p.name}</option>)}
            </select>
          </label>
          <label className="flex flex-col gap-1 text-[13px] font-bold">{t.orders.dropoff}
            <select value={f.dropoff} onChange={e => setF(x => ({ ...x, dropoff: e.target.value }))} className={field}>
              <option value="">{t.common.choose}</option>
              {places.filter(p => p.key !== f.pickup).map(p => <option key={p.key} value={p.key}>{p.name}</option>)}
            </select>
          </label>
          {canEdit && <AddAddress places={places} start="dropoff" reload={reload} className="col-span-2" onUse={(end, key) => setF(x => ({ ...x, [end]: key }))} />}
          <label className="flex flex-col gap-1 text-[13px] font-bold">{t.orders.weightKg}
            <input type="number" min={1} max={40000} value={f.weight} onChange={e => setF(x => ({ ...x, weight: e.target.value }))} className={field} />
          </label>
          <label className="flex items-end gap-2 pb-2 text-[14px] font-bold">
            <input type="checkbox" checked={f.urgent} onChange={e => setF(x => ({ ...x, urgent: e.target.checked }))} className="size-5 accent-[var(--fm-amber)]" />
            {t.orders.urgentPlus}
          </label>
        </div>
        {err && <p className="text-[13px] font-bold text-act-text">{err}</p>}
        {q && valid && (
          <section aria-label={t.orders.quoteResult} className="flex flex-col gap-1.5 rounded-[14px] bg-[var(--fm-solid)] p-4">
            <div className="flex items-baseline justify-between gap-3">
              <span className="text-[14px] text-muted-ink">{tr(q.vehicle_label)} · {num(q.km)} {t.common.km} · {num(q.driver_hours)} {t.common.h}</span>
              <span className="text-[26px] font-extrabold tracking-[-0.4px]">{eur(q.price_eur)} <span className="text-[13px] font-medium text-muted-ink">{t.common.exclVat}</span></span>
            </div>
            {row(q.energy_unit === 'L' ? t.orders.fuel : t.orders.electricity, eur(q.energy_eur))}
            {row(t.orders.driverTime, eur(q.driver_eur))}
            {row(t.orders.tolls, eur(q.tolls_eur))}
            {row(t.orders.cost, eur(q.cost_eur), true)}
            {row(t.orders.profit(num(q.margin_pct), !!q.urgent_surcharge_pct), net(q.profit_eur))}
            <p className="text-[12px] text-muted-ink">{t.orders.emptyNote}</p>
          </section>
        )}
        <section aria-label={t.orders.pricing} className="flex flex-col gap-2">
          <h3 className="text-[15px] font-extrabold">{t.orders.pricing}{!canEdit && <span className="ml-2 text-[12px] font-bold text-muted-ink">{t.orders.readOnly}</span>}</h3>
          <div className="grid grid-cols-2 gap-2.5 sm:grid-cols-3">
            {RATE_FIELDS.map(r => (
              <label key={r.key} className="flex flex-col gap-1 text-[12px] font-bold">{t.common.rates[r.key]}
                <input type="number" step={r.step} min={0} disabled={!canEdit} value={draft[r.key] ?? ''}
                  onChange={e => setDraft(d => ({ ...d, [r.key]: e.target.value }))} className={field} />
              </label>
            ))}
          </div>
          <p className="text-[12px] text-muted-ink">{t.orders.pricingHelp}</p>
          {canEdit && (
            <Btn tone="primary" disabled={saving || changed.length === 0} onClick={save}>
              {saving ? t.common.saving : saved ? t.orders.saved : changed.length ? t.orders.saveChanges(changed.length) : t.orders.noChanges}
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

/** Orders from pasted text: read an email or message (simple rules on the server; Claude only suggests what they
 *  couldn't read, if it is on), check the draft, then Create order. Nothing is created before that button. */
function PasteOrderDialog({ places, reload, initial, onClose, onCreate }: {
  places: Place[]
  reload: () => Promise<void>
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
  const valid = f.pickup && f.dropoff && f.pickup !== f.dropoff && w >= 1 && w <= 40000 && deadlineOk(f.deadline)
  const field = 'min-h-10 rounded-[12px] border border-line bg-chip px-3 text-[14px] text-ink outline-none focus-visible:border-amber'
  const flag = (k: string) => draft?.check.includes(k) ? 'border-watch' : ''
  return (
    <Dialog open onOpenChange={o => { if (!o) onClose() }}>
      <DialogContent className="glass max-h-[92vh] max-w-[620px] overflow-y-auto rounded-[22px] border-0 p-6 text-ink sm:max-w-[620px]">
        <DialogTitle className="text-[20px] font-extrabold tracking-[-0.3px]">{t.orders.paste}</DialogTitle>
        <DialogDescription className="text-[13px] text-muted-ink">
          {t.orders.pasteHelp}
        </DialogDescription>
        <textarea value={text} onChange={e => { setText(e.target.value); setDraft(null) }} rows={draft ? 4 : 8} maxLength={5000}
          aria-label={t.orders.message} placeholder={t.orders.pasteExample}
          className="rounded-[14px] border border-line bg-chip p-3 text-[14px] outline-none focus-visible:border-amber" />
        {!draft && <Btn tone="primary" disabled={busy || text.trim().length < 10} onClick={read}>{busy ? t.orders.reading : t.orders.read}</Btn>}
        {err && <p className="text-[13px] font-bold text-act-text">{err}</p>}
        {draft && <>
          <section aria-label={t.orders.whatRead} className="rounded-[14px] bg-[var(--fm-solid)] p-3 text-[13px] leading-[1.55]">
            {draft.found.length > 0 && <ul className="list-disc pl-5">{draft.found.map(x => <li key={x}>{tr(x)}</li>)}</ul>}
            {draft.missing.length > 0 && <p className="mt-1 font-bold text-watch-text">{(draft.suggestions.length > 0 ? t.orders.notClear : t.orders.notInMessage)(draft.missing.map(x => tr(x)).join(', '))}</p>}
          </section>
          {draft.suggestions.length > 0 && (
            <section aria-label={t.orders.aiSuggestions} className="flex flex-col gap-2 rounded-[14px] border border-line p-3 text-[13px]">
              <p className="font-bold">{t.orders.aiCheck}</p>
              {draft.suggestions.map(s => {
                const used = f[s.field] === String(s.value)
                return (
                  <div key={s.field} className="flex items-center justify-between gap-3">
                    <span className="min-w-0 break-words"><b>{t.orders.field[s.field]}: {s.label}</b>
                      <span className="block text-muted-ink">“{s.quote}”</span></span>
                    <Btn type="button" disabled={used} aria-label={t.orders.useThis(`${t.orders.field[s.field]}: ${s.label}`)}
                      onClick={() => setF(x => ({ ...x, [s.field]: String(s.value) }))}>{used ? t.orders.used : t.orders.use}</Btn>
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
                priority: f.urgent ? 'urgent' : 'normal', deadline: f.deadline.trim() || undefined, customer: f.customer.trim() || undefined })
            } finally { setBusy(false) }
          }}>
            <label className="flex flex-col gap-1 text-[13px] font-bold">{t.orders.pickup}
              <select required value={f.pickup} onChange={e => setF(x => ({ ...x, pickup: e.target.value }))} className={cn(field, flag('pickup'))}>
                <option value="">{t.common.choose}</option>
                {places.map(p => <option key={p.key} value={p.key}>{p.name}</option>)}
              </select>
            </label>
            <label className="flex flex-col gap-1 text-[13px] font-bold">{t.orders.dropoff}
              <select required value={f.dropoff} onChange={e => setF(x => ({ ...x, dropoff: e.target.value }))} className={cn(field, flag('dropoff'))}>
                <option value="">{t.common.choose}</option>
                {places.filter(p => p.key !== f.pickup).map(p => <option key={p.key} value={p.key}>{p.name}</option>)}
              </select>
            </label>
            <AddAddress places={places} start={f.pickup ? 'dropoff' : 'pickup'} reload={reload} className="col-span-2" onUse={(end, key) => setF(x => ({ ...x, [end]: key }))} />
            <label className="flex flex-col gap-1 text-[13px] font-bold">{t.orders.weightKg}{draft.weight_estimated && <span className="font-normal text-watch-text"> {t.orders.estimated}</span>}
              <input type="number" min={1} max={40000} required value={f.weight} onChange={e => setF(x => ({ ...x, weight: e.target.value }))} className={cn(field, flag('weight'))} />
            </label>
            <label className="flex flex-col gap-1 text-[13px] font-bold">{t.orders.field.cargo}
              <input value={f.cargo} maxLength={80} onChange={e => setF(x => ({ ...x, cargo: e.target.value }))} placeholder={t.orders.generalCargo} className={field} />
            </label>
            <label className="flex flex-col gap-1 text-[13px] font-bold">{t.orders.deadlineHm}
              <input value={f.deadline} maxLength={5} onChange={e => setF(x => ({ ...x, deadline: e.target.value }))} placeholder={t.orders.usualWindow} className={field} />
            </label>
            <label className="flex flex-col gap-1 text-[13px] font-bold">{t.orders.field.customer}
              <input value={f.customer} maxLength={80} onChange={e => setF(x => ({ ...x, customer: e.target.value }))} className={field} />
            </label>
            <label className="col-span-2 flex items-center gap-2 text-[14px] font-bold">
              <input type="checkbox" checked={f.urgent} onChange={e => setF(x => ({ ...x, urgent: e.target.checked }))} className="size-5 accent-[var(--fm-amber)]" />{t.orders.urgent}
            </label>
            <Btn type="button" className="col-span-2 sm:col-span-1" onClick={() => setDraft(null)}>{t.orders.readAgain}</Btn>
            <Btn tone="primary" type="submit" className="col-span-2 sm:col-span-1" disabled={busy || !valid}>{busy ? t.orders.creating : t.orders.create}</Btn>
          </form>
        </>}
      </DialogContent>
    </Dialog>
  )
}
