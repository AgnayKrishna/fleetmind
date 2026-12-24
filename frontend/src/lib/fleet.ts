// Shared rules: the six vehicle statuses from DESIGN.md, agent names, roles, money formatting.
import type { AffectedDelivery, DriverHours, FleetState, Role, Vehicle } from './types'

export type StatusKey = 'route' | 'loading' | 'parked' | 'risk' | 'act' | 'nosignal'

export const STATUS: Record<StatusKey, { label: string; dot: string; tint: string; text: string }> = {
  route: { label: 'On route', dot: 'var(--fm-good)', tint: 'var(--fm-good-tint)', text: 'var(--fm-good-text)' },
  loading: { label: 'Loading', dot: 'var(--fm-load)', tint: 'var(--fm-load-tint)', text: 'var(--fm-load-text)' },
  parked: { label: 'Parked', dot: 'var(--fm-park-dot)', tint: 'var(--fm-park-tint)', text: 'var(--fm-park-text)' },
  risk: { label: 'Delay risk', dot: 'var(--fm-watch)', tint: 'var(--fm-watch-tint)', text: 'var(--fm-watch-text)' },
  act: { label: 'Act now', dot: 'var(--fm-act)', tint: 'var(--fm-act-tint)', text: 'var(--fm-act-text)' },
  nosignal: { label: 'No signal', dot: 'var(--fm-muted)', tint: 'transparent', text: 'var(--fm-park-text)' },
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
  v.gps?.state === 'never' ? 'No position yet' : v.gps?.state === 'no_signal' ? `No signal since ${v.gps.since}` : null

/** Where every position on the screen comes from. A company has one or the other, never both. */
export const sourceLabel = (s: Pick<FleetState, 'company'>) => (s.company.mode === 'live' ? 'Live GPS' : 'Simulation')

/** Driving now. A live vehicle: only if its tracker says so. */
export const isMoving = (v: Vehicle) => v.gps ? v.gps.state === 'ok' && (v.gps.speed_kmh ?? 0) >= 5
  : MOVING.includes(v.status) && v.status !== 'routing'

/** What the vehicle is doing, in plain words. */
export const DOING: Record<string, string> = {
  to_pickup: 'Driving to pickup', to_dropoff: 'Delivering', to_depot: 'Back to depot', to_fuel: 'To fuel or charger',
  routing: 'Planning route', loading: 'Loading', unloading: 'Unloading', idle: 'Free', break: 'Driver break',
  refuel: 'Refuelling or charging', broken: 'Broken down', service: 'In service',
}
/** DOING for one vehicle: a break during a two-day order is the 11 h night rest. */
export const doing = (v: { status: string; night_rest?: boolean }) =>
  v.night_rest ? 'Night rest (11 h)' : DOING[v.status] ?? v.status

export const VEHICLE_COLOR: Record<Vehicle['type'], string> = {
  truck_diesel: 'var(--fm-v-diesel)', van_diesel: 'var(--fm-v-van)',
  truck_ev: 'var(--fm-v-ev-truck)', van_ev: 'var(--fm-v-ev-van)',
}
export const isTruck = (v: Pick<Vehicle, 'type'>) => v.type.startsWith('truck')

/** The AI team: backend agent name -> person in the UI. */
export const TEAM: { agent: string; name: string; role: string; superOnly?: boolean }[] = [
  { agent: 'Orchestrator', name: 'Atlas', role: 'Lead' },
  { agent: 'Dispatch Agent', name: 'Dina', role: 'Dispatch' },
  { agent: 'Maintenance Agent', name: 'Max', role: 'Maintenance' },
  { agent: 'Route Agent', name: 'Ruta', role: 'Routes' },
  { agent: 'Fuel & Cost Agent', name: 'Leo', role: 'Fuel and cost' },
  { agent: 'GTM Agent', name: 'Gita', role: 'Sales outreach', superOnly: true },
]
export const personOf = (agent: string) => TEAM.find(t => t.agent === agent)?.name ?? (agent === 'Fleet manager' ? 'You' : agent)

export const ROLE_LABEL: Record<Role, string> = {
  superadmin: 'Super admin', logistics_admin: 'Company admin', employee: 'Dispatcher', driver: 'Driver', guest: 'Guest',
}

export const can = {
  write: (r?: Role) => r === 'logistics_admin' || r === 'employee',
  admin: (r?: Role) => r === 'logistics_admin',
  sim: (r?: Role) => r === 'logistics_admin' || r === 'superadmin',
  history: (r?: Role) => r === 'logistics_admin' || r === 'superadmin' || r === 'guest',
  gtm: (r?: Role) => r === 'superadmin',
}

export const eur = (v: number | null | undefined, digits = 0) =>
  v == null ? '—' : '€' + v.toLocaleString('en-GB', { minimumFractionDigits: digits, maximumFractionDigits: digits })

// Order prices, quotes, revenue and profit are always before VAT; invoices add 21% VAT on top.
export const EXCL_VAT = 'excl. VAT'
export const net = (v: number | null | undefined, digits = 0) => (v == null ? '—' : `${eur(v, digits)} ${EXCL_VAT}`)

export const hhmm = (clock: string) => clock.slice(-5)

export const LOW_ENERGY_PCT = 20

/** The company's pricing rates (Quote dialog and the Settings page). */
export const RATE_FIELDS: { key: string; label: string; step: number }[] = [
  { key: 'pricing_diesel_eur_l', label: 'Diesel, € per litre', step: 0.01 },
  { key: 'pricing_electricity_eur_kwh', label: 'Electricity, € per kWh', step: 0.01 },
  { key: 'pricing_driver_eur_h', label: 'Driver, € per hour', step: 0.5 },
  { key: 'pricing_toll_truck_eur_km', label: 'Tolls trucks, € per km', step: 0.01 },
  { key: 'pricing_toll_van_eur_km', label: 'Tolls vans, € per km', step: 0.01 },
  { key: 'pricing_margin_pct', label: 'Target margin, %', step: 1 },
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
  const state = d.late_min ? `${d.late_min} min late`
    : d.late_if_wait ? d.late_min_if_wait == null ? 'late, even if it leaves now' : `late if it waits (${d.late_min_if_wait} min)`
    : d.cargo_on_board ? 'load on board' : d.waiting_for_vehicle ? 'needs a vehicle' : 'on time'
  return `${d.id} ${place(d.pickup)} → ${place(d.dropoff)}, due ${d.deadline}: ${state}`
}

const HOURS_TITLE: Record<string, string> = {
  break: 'break due', day: 'daily driving limit', day_extend: '9 h of driving reached', week: 'weekly driving limit (56 h)',
  fortnight: 'two-week driving limit (90 h)', rest: 'daily rest due', weekly_rest: 'weekly rest due',
}

/** Minutes as "2 h 05" or "40 min". */
export function hmin(min: number) {
  const m = Math.max(0, Math.round(min))
  return m >= 60 ? `${Math.floor(m / 60)} h ${String(m % 60).padStart(2, '0')}` : `${m} min`
}

/** "Next: 45 min break in 1 h 20" / "Next: daily rest in 40 min" for the co-pilot lines. */
export function nextStopText(h: DriverHours) {
  if (h.next_stop === 'break') return `${h.next_break.length_min} min break in ${hmin(h.next_break.in_min)}`
  if (h.next_stop === 'daily_rest') return `daily rest (${hmin(h.daily_rest.length_min)}) in ${hmin(h.stop_in_min)}`
  return `weekly rest in ${hmin(h.stop_in_min)} of driving`
}

/** The service plans that are due soon or overdue, most urgent first (as the server sorts them). */
export const dueService = (v: Pick<Vehicle, 'service_plans'>) =>
  (v.service_plans ?? []).filter(p => p.status === 'overdue' || p.status === 'due soon')
export const upper = (s: string) => s.charAt(0).toUpperCase() + s.slice(1)

/** "Needs you": only things a human should look at, each with one clear action. */
export function attention(s: FleetState, canWrite: boolean): AttentionItem[] {
  const out: AttentionItem[] = []
  // breakdowns: one problem card with the affected deliveries and a suggested fix (its approval folds into it)
  const problems = s.problems ?? []
  const folded = new Set(problems.filter(p => p.fix?.action === 'approval').map(p => p.fix!.id))
  for (const p of problems) {
    const f = p.fix
    const appr = f?.action === 'approval' ? s.approvals.find(a => a.id === f.id) : undefined
    const action: AttentionItem['action'] =
      f?.action === 'approval' && f.id ? { label: appr?.can_decide ? 'Review' : 'View', kind: 'approval', id: f.id }
      : f?.action === 'assign' && f.id && canWrite ? { label: f.label ?? 'Send', kind: 'assign', id: f.id, vehicle: f.vehicle }
      : { label: 'Show', kind: 'vehicle', id: p.vehicle }
    out.push({ key: p.key, tone: 'act', title: p.title,
      detail: `${p.fault ?? 'Fault'}. ${p.ready_at ? `Repair ready about ${p.ready_at}.` : 'The repair time isn’t known.'}`,
      deliveries: p.deliveries, fix: f?.text, action, vehicle: p.vehicle })
  }
  for (const a of s.approvals)
    if (!folded.has(a.id))
      out.push({ key: 'a' + a.id, tone: 'act', title: a.title, detail: a.summary,
        action: { label: a.can_decide ? 'Review' : 'View', kind: 'approval', id: a.id } })
  const inApproval = (id: string) => s.approvals.some(a => `${a.title} ${a.summary}`.includes(id))
  const hasProblem = (id: string) => problems.some(p => p.vehicle === id)
  for (const v of s.vehicles) {
    if (v.status === 'broken' && !inApproval(v.id) && !hasProblem(v.id))
      out.push({ key: 'b' + v.id, tone: 'act', title: `${v.id} broke down`, detail: v.fault ?? 'Waiting for repair.',
        action: { label: 'Show', kind: 'vehicle', id: v.id }, vehicle: v.id })
    const t = v.trip
    if (t && t.cargo && t.on_time === false)
      out.push({ key: 'l' + v.id, tone: 'watch', title: `${v.job_id} running ${t.late_min} min late`,
        detail: `${v.id} to ${t.dropoff}, deadline ${t.deadline}.`, action: { label: 'Show', kind: 'vehicle', id: v.id },
        vehicle: v.id })
    const silent = signalText(v)
    if (silent && v.job_id && v.status !== 'broken')
      out.push({ key: 'g' + v.id, tone: 'watch', title: `${v.id}: ${silent.toLowerCase()}`,
        detail: `On ${v.job_id}. Its arrival time is only an estimate. Call ${v.driver} or check the tracker.`,
        action: { label: 'Show', kind: 'vehicle', id: v.id }, vehicle: v.id })
    if (v.energy_pct != null && v.energy_pct < LOW_ENERGY_PCT &&!v.fuel_stop && !['refuel', 'broken', 'service'].includes(v.status)) {
      const st = canWrite && v.mine ? v.energy_stop : null
      const ev = v.unit === 'kWh'
      out.push({ key: 'e' + v.id, tone: 'amber', title: `${v.id} low on ${ev ? 'charge' : 'fuel'}`,
        detail: st ? `${v.energy_pct}% left. ${st.name}, +${st.detour_km} km` + (ev ? `, ${st.kw} kW.`
          : `, €${st.price_eur_l?.toFixed(2)}/L${(st.saving_eur ?? 0) > 0 ? `, saves €${st.saving_eur}` : ''}.`)
          : `${v.energy_pct}% left, about ${v.range_km} km.`,
        action: st ? { label: ev ? `Charge now · ${st.minutes} min` : 'Refuel now', kind: 'energy', id: v.id }
          : { label: 'Show', kind: 'vehicle', id: v.id }, sample: !!st?.sample, vehicle: v.id })
    }
    // driving-time co-pilot: drivers on a job close to (or past) an EU 561/2006 limit. A break that is just
    // coming up isn't listed (drivers take those on their own); it shows in My shift and on the driver's phone.
    const h = v.hours
    if (h && h.warning && h.level !== 'ok' && (v.job_id || MOVING.includes(v.status)) && h.warning.code !== 'break_soon')
      out.push({ key: 'h' + v.id, tone: h.level === 'soon' ? 'watch' : 'act',
        title: `${v.id}: ${HOURS_TITLE[h.warning.code.replace(/_(soon|now|over)$/, '')] ?? 'driving time'}`,
        detail: `${v.driver}. ${h.warning.text}`, action: { label: 'Show', kind: 'vehicle', id: v.id }, vehicle: v.id })
  }
  for (const j of s.jobs)
    if (j.status === 'pending' && j.window_end < s.sim)
      out.push({ key: 'o' + j.id, tone: 'watch', title: `${j.id} not picked up`,
        detail: `${j.pickup.name}, was due ${j.window_end_str}.`, action: { label: 'Show', kind: 'job', id: j.id } })
  // service reminders come last (nothing is late today because of them): one card per vehicle, overdue ones first
  const service = s.vehicles.map(v => ({ v, due: dueService(v) })).filter(x => x.due.length)
    .sort((a, b) => Number(b.due[0].status === 'overdue') - Number(a.due[0].status === 'overdue'))
  for (const { v, due } of service)
    out.push({ key: 's' + v.id, tone: due[0].status === 'overdue' ? 'watch' : 'amber', title: `${v.id}: ${due[0].name} ${due[0].status}`,
      detail: `${upper(due[0].text)}.${due.length > 1 ? ` And ${due.length - 1} more.` : ''}`,
      action: { label: 'Show', kind: 'service', id: v.id }, vehicle: v.id })
  return out
}
