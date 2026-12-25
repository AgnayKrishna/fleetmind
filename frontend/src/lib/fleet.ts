// Shared rules: the six vehicle statuses from DESIGN.md, agent names, roles, money formatting. The words come from src/i18n.
import { euro, pick, t, tr } from '@/i18n'
import type { AffectedDelivery, DriverHours, FleetState, Role, Vehicle } from './types'

export type StatusKey = 'route' | 'loading' | 'parked' | 'risk' | 'act' | 'nosignal'

export const STATUS: Record<StatusKey, { dot: string; tint: string; text: string }> = {
  route: { dot: 'var(--fm-good)', tint: 'var(--fm-good-tint)', text: 'var(--fm-good-text)' },
  loading: { dot: 'var(--fm-load)', tint: 'var(--fm-load-tint)', text: 'var(--fm-load-text)' },
  parked: { dot: 'var(--fm-park-dot)', tint: 'var(--fm-park-tint)', text: 'var(--fm-park-text)' },
  risk: { dot: 'var(--fm-watch)', tint: 'var(--fm-watch-tint)', text: 'var(--fm-watch-text)' },
  act: { dot: 'var(--fm-act)', tint: 'var(--fm-act-tint)', text: 'var(--fm-act-text)' },
  nosignal: { dot: 'var(--fm-muted)', tint: 'transparent', text: 'var(--fm-park-text)' },
}
export const STATUS_ORDER: StatusKey[] = ['act', 'risk', 'route', 'loading', 'parked', 'nosignal']

const MOVING = ['to_pickup', 'to_dropoff', 'to_depot', 'to_fuel', 'routing']

export function statusOf(v: Vehicle): StatusKey {
  if (v.status === 'broken') return 'act'
  if (signalText(v)) return 'nosignal'
  if (v.trip && v.trip.cargo && v.trip.on_time === false) return 'risk'
  if (v.status === 'loading' || v.status === 'unloading') return 'loading'
  if (MOVING.includes(v.status)) return 'route'
  return 'parked'
}

/** "No signal since 14:05" or "No position yet" for a live vehicle that is silent, else null. */
export const signalText = (v: Pick<Vehicle, 'gps'>) =>
  v.gps?.state === 'never' ? t.common.noPosition : v.gps?.state === 'no_signal' ? t.common.noSignalSince(tr(v.gps.since ?? '')) : null

/** Where every position on the screen comes from. A company has one or the other, never both. */
export const sourceLabel = (s: Pick<FleetState, 'company'>) => (s.company.mode === 'live' ? t.common.liveGps : t.common.simulation)

/** Driving now. A live vehicle: only if its tracker says so. */
export const isMoving = (v: Vehicle) => v.gps ? v.gps.state === 'ok' && (v.gps.speed_kmh ?? 0) >= 5
  : MOVING.includes(v.status) && v.status !== 'routing'

/** What one vehicle is doing, in plain words. A break during a two-day order is the 11 h night rest. */
export const doing = (v: { status: string; night_rest?: boolean }) =>
  v.night_rest ? t.common.nightRest : pick(t.common.doing, v.status) ?? v.status

export const VEHICLE_COLOR: Record<Vehicle['type'], string> = {
  truck_diesel: 'var(--fm-v-diesel)', van_diesel: 'var(--fm-v-van)',
  truck_ev: 'var(--fm-v-ev-truck)', van_ev: 'var(--fm-v-ev-van)',
}
export const isTruck = (v: Pick<Vehicle, 'type'>) => v.type.startsWith('truck')

/** The AI team: backend agent name -> person in the UI. What each one does is in t.common.team. */
export const TEAM: { agent: keyof typeof t.common.team; name: string; superOnly?: boolean }[] = [
  { agent: 'Orchestrator', name: 'Atlas' },
  { agent: 'Dispatch Agent', name: 'Dina' },
  { agent: 'Maintenance Agent', name: 'Max' },
  { agent: 'Route Agent', name: 'Ruta' },
  { agent: 'Fuel & Cost Agent', name: 'Leo' },
  { agent: 'GTM Agent', name: 'Gita', superOnly: true },
]
export const personOf = (agent: string) => TEAM.find(m => m.agent === agent)?.name ?? (agent === 'Fleet manager' ? t.common.you : agent)

export const can = {
  write: (r?: Role) => r === 'logistics_admin' || r === 'employee',
  admin: (r?: Role) => r === 'logistics_admin',
  sim: (r?: Role) => r === 'logistics_admin' || r === 'superadmin',
  history: (r?: Role) => r === 'logistics_admin' || r === 'superadmin' || r === 'guest',
  gtm: (r?: Role) => r === 'superadmin',
}

export const eur = (v: number | null | undefined, digits = 0) => (v == null ? '—' : euro(v, digits))

// Order prices, quotes, revenue and profit are always before VAT (t.common.exclVat); invoices add 21% VAT on top.
export const net = (v: number | null | undefined, digits = 0) => (v == null ? '—' : `${eur(v, digits)} ${t.common.exclVat}`)

export const hhmm = (clock: string) => clock.slice(-5)

export const LOW_ENERGY_PCT = 20

/** The company's pricing rates (Quote dialog and the Settings page). Their labels are in t.common.rates. */
export const RATE_FIELDS: { key: keyof typeof t.common.rates; step: number }[] = [
  { key: 'pricing_diesel_eur_l', step: 0.01 },
  { key: 'pricing_electricity_eur_kwh', step: 0.01 },
  { key: 'pricing_driver_eur_h', step: 0.5 },
  { key: 'pricing_toll_truck_eur_km', step: 0.01 },
  { key: 'pricing_toll_van_eur_km', step: 0.01 },
  { key: 'pricing_margin_pct', step: 1 },
]

export interface AttentionItem {
  key: string
  tone: 'act' | 'watch' | 'amber'
  title: string
  detail: string
  action?: { label: string; kind: 'approval' | 'energy' | 'vehicle' | 'job' | 'assign' | 'dismiss' | 'service'; id: string; vehicle?: string }
  sample?: boolean
  vehicle?: string
  /** problem cards (breakdown, what-if): the deliveries it hits and a suggested fix */
  deliveries?: AffectedDelivery[]
  fix?: string
  whatIf?: boolean
}

/** One line per affected delivery on a problem card. */
export function deliveryLine(d: AffectedDelivery) {
  const place = (n: string) => n.replace(/\s*\(.*\)$/, '')
  const state = d.late_min ? t.common.minLate(d.late_min)
    : d.late_if_wait ? d.late_min_if_wait == null ? t.map.lateAnyway : t.map.lateIfWaits(d.late_min_if_wait)
    : d.cargo_on_board ? t.map.onBoard : d.waiting_for_vehicle ? t.map.needsVehicle : t.common.onTime
  return t.map.delivery(d.id, place(d.pickup), place(d.dropoff), tr(d.deadline), state)
}

/** Minutes as "2 h 05" or "40 min". */
export function hmin(min: number) {
  const m = Math.max(0, Math.round(min))
  return m >= 60 ? `${Math.floor(m / 60)} ${t.common.h} ${String(m % 60).padStart(2, '0')}` : `${m} ${t.common.min}`
}

/** "Next: 45 min break in 1 h 20" / "Next: daily rest in 40 min" for the co-pilot lines. */
export function nextStopText(h: DriverHours) {
  if (h.next_stop === 'break') return t.map.nextBreak(h.next_break.length_min, hmin(h.next_break.in_min))
  if (h.next_stop === 'daily_rest') return t.map.nextDailyRest(hmin(h.daily_rest.length_min), hmin(h.stop_in_min))
  return t.map.nextWeeklyRest(hmin(h.stop_in_min))
}

/** The service plans that are due soon or overdue, most urgent first (as the server sorts them). */
export const dueService = (v: Pick<Vehicle, 'service_plans'>) =>
  (v.service_plans ?? []).filter(p => p.status === 'overdue' || p.status === 'due soon')
export const upper = (s: string) => s.charAt(0).toUpperCase() + s.slice(1)

/** "Needs you": only things a human should look at, each with one clear action. */
export function attention(s: FleetState, canWrite: boolean): AttentionItem[] {
  const out: AttentionItem[] = []
  const m = t.map, show = t.common.show
  // breakdowns: one problem card with the affected deliveries and a suggested fix (its approval folds into it)
  const problems = s.problems ?? []
  const folded = new Set(problems.filter(p => p.fix?.action === 'approval').map(p => p.fix!.id))
  for (const p of problems) {
    const f = p.fix
    const appr = f?.action === 'approval' ? s.approvals.find(a => a.id === f.id) : undefined
    const action: AttentionItem['action'] =
      f?.action === 'approval' && f.id ? { label: appr?.can_decide ? m.review : m.view, kind: 'approval', id: f.id }
      : f?.action === 'assign' && f.id && canWrite ? { label: f.label ? tr(f.label) : t.common.send, kind: 'assign', id: f.id, vehicle: f.vehicle }
      : { label: show, kind: 'vehicle', id: p.vehicle }
    out.push({ key: p.key, tone: 'act', title: tr(p.title),
      detail: `${p.fault ? tr(p.fault) : m.fault}. ${p.ready_at ? m.repairReady(tr(p.ready_at)) : m.repairUnknown}`,
      deliveries: p.deliveries, fix: f ? tr(f.text) : undefined, action, vehicle: p.vehicle })
  }
  for (const a of s.approvals)
    if (!folded.has(a.id))
      out.push({ key: 'a' + a.id, tone: 'act', title: tr(a.title), detail: tr(a.summary),
        action: { label: a.can_decide ? m.review : m.view, kind: 'approval', id: a.id } })
  const inApproval = (id: string) => s.approvals.some(a => `${a.title} ${a.summary}`.includes(id))
  const hasProblem = (id: string) => problems.some(p => p.vehicle === id)
  for (const v of s.vehicles) {
    if (v.status === 'broken' && !inApproval(v.id) && !hasProblem(v.id))
      out.push({ key: 'b' + v.id, tone: 'act', title: m.brokeDown(v.id), detail: v.fault ? tr(v.fault) : m.waitingRepair,
        action: { label: show, kind: 'vehicle', id: v.id }, vehicle: v.id })
    const trip = v.trip
    if (trip && trip.cargo && trip.on_time === false)
      out.push({ key: 'l' + v.id, tone: 'watch', title: m.runningLate(v.job_id ?? v.id, trip.late_min ?? 0),
        detail: m.runningLateText(v.id, trip.dropoff ?? trip.destination, tr(trip.deadline ?? '')), action: { label: show, kind: 'vehicle', id: v.id },
        vehicle: v.id })
    if (signalText(v) && v.job_id && v.status !== 'broken')
      out.push({ key: 'g' + v.id, tone: 'watch', title: `${v.id}: ${v.gps?.state === 'never' ? m.silentNever : m.silentSince(tr(v.gps?.since ?? ''))}`,
        detail: m.silentText(v.job_id, v.driver),
        action: { label: show, kind: 'vehicle', id: v.id }, vehicle: v.id })
    if (v.energy_pct != null && v.energy_pct < LOW_ENERGY_PCT && !v.fuel_stop && !['refuel', 'broken', 'service'].includes(v.status)) {
      const st = canWrite && v.mine ? v.energy_stop : null
      const ev = v.unit === 'kWh'
      out.push({ key: 'e' + v.id, tone: 'amber', title: ev ? m.lowCharge(v.id) : m.lowFuel(v.id),
        detail: st ? m.leftStation(v.energy_pct, st.name, st.detour_km) + (ev ? `, ${st.kw} kW.`
          : `, ${eur(st.price_eur_l, 2)}/L${(st.saving_eur ?? 0) > 0 ? `, ${m.saves(eur(st.saving_eur, Number.isInteger(st.saving_eur) ? 0 : 2))}` : ''}.`)
          : m.leftKm(v.energy_pct, v.range_km),
        action: st ? { label: ev ? m.chargeNowMin(st.minutes) : m.refuelNow, kind: 'energy', id: v.id }
          : { label: show, kind: 'vehicle', id: v.id }, sample: !!st?.sample, vehicle: v.id })
    }
    // driving-time co-pilot: drivers on a job close to (or past) an EU 561/2006 limit. A break that is just
    // coming up isn't listed (drivers take those on their own); it shows in My shift and on the driver's phone.
    const h = v.hours
    if (h && h.warning && h.level !== 'ok' && (v.job_id || MOVING.includes(v.status)) && h.warning.code !== 'break_soon')
      out.push({ key: 'h' + v.id, tone: h.level === 'soon' ? 'watch' : 'act',
        title: `${v.id}: ${pick(m.hoursTitle, h.warning.code.replace(/_(soon|now|over)$/, '')) ?? m.drivingTime}`,
        detail: `${v.driver}. ${tr(h.warning.text)}`, action: { label: show, kind: 'vehicle', id: v.id }, vehicle: v.id })
  }
  for (const j of s.jobs)
    if (j.status === 'pending' && j.window_end < s.sim)
      out.push({ key: 'o' + j.id, tone: 'watch', title: m.notPickedUp(j.id),
        detail: m.wasDue(j.pickup.name, tr(j.window_end_str)), action: { label: show, kind: 'job', id: j.id } })
  // service reminders come last (nothing is late today because of them): one card per vehicle, overdue ones first
  const service = s.vehicles.map(v => ({ v, due: dueService(v) })).filter(x => x.due.length)
    .sort((a, b) => Number(b.due[0].status === 'overdue') - Number(a.due[0].status === 'overdue'))
  for (const { v, due } of service)
    out.push({ key: 's' + v.id, tone: due[0].status === 'overdue' ? 'watch' : 'amber',
      title: `${v.id}: ${tr(due[0].name)} ${t.common.serviceStatus[due[0].status]}`,
      detail: `${upper(tr(due[0].text))}.${due.length > 1 ? ` ${m.andMore(due.length - 1)}` : ''}`,
      action: { label: show, kind: 'service', id: v.id }, vehicle: v.id })
  return out
}
