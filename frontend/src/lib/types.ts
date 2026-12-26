// Shapes returned by the FastAPI backend (backend/app.py, backend/sim.py).
import type { Lang } from '@/i18n/lang.ts'

export type Role = 'superadmin' | 'logistics_admin' | 'employee' | 'driver' | 'guest'

export interface User {
  username: string
  name: string
  role: Role
  vehicle_id?: string | null
  must_change_password?: boolean     // signed in with a temporary password: only the change-password screen works
  lang?: Lang | null                 // the language saved on the account; null = never chosen
}

export interface Place { key?: string; name: string; lat: number; lon: number }

export interface Trip {
  destination: string
  remaining_km: number
  eta: string
  deadline?: string
  on_time?: boolean
  late_min?: number
  cargo?: string
  weight?: number
  priority?: string
  pickup?: string
  dropoff?: string
  customer_notified?: boolean
  multi_day?: boolean
  night_rest?: 'ahead' | 'now' | 'done' | null
  counted_from?: 'depot' | 'last position' | null    // live, without a fresh position: what the estimate starts from
}

/** A live vehicle's GPS signal (backend World.gps_view). null in a simulation. since: time of the last good position. */
export interface Gps {
  state: 'ok' | 'no_signal' | 'never'
  since?: string
  speed_kmh?: number | null
  heading?: number | null       // compass degrees
  parked?: boolean
  source?: string | null        // Mapon | Teltonika
  at_stop?: string | null       // stands at its next stop; the driver still has to confirm the arrival
}

export interface EnergyStop {
  id: string
  name: string
  lat: number
  lon: number
  detour_km: number
  near_route: boolean
  sample: boolean
  minutes: number
  cost_eur: number
  price_eur_l?: number
  litres?: number
  saving_eur?: number
  kw?: number
  kwh?: number
  price_eur_kwh?: number
}

/** Driving-time co-pilot (EU 561/2006), from backend/hours.py. All times in minutes. */
export interface HoursWarning { code: string; text: string; min: number }
export interface DriverHours {
  level: 'ok' | 'soon' | 'now' | 'over'
  warning: HoursWarning | null
  warnings: (HoursWarning & { level: 'soon' | 'now' | 'over' })[]
  drive_today_min: number
  drive_left_today_min: number
  daily_limit_min: number
  extended_today: boolean
  extensions_left: number
  drive_week_min: number
  drive_left_week_min: number
  fortnight_binds: boolean
  next_break: { in_min: number; length_min: number }
  stop_in_min: number
  next_stop: 'break' | 'daily_rest' | 'weekly_rest'
  daily_rest: { length_min: number; latest_start: number; latest_start_str: string; reduced_left: number }
  weekly_rest: { due_by: number; due_by_str: string; length_min: number }
}

/** A service reminder of one vehicle and its state now (backend World.service_view). */
export interface ServicePlan {
  id: string
  name: string
  every_km: number | null
  every_months: number | null
  fixed_date: string | null      // one date (insurance, inspection) instead of "every ..."
  last_km: number | null
  last_date: string | null
  warn_km: number | null
  warn_days: number | null
  status: 'overdue' | 'due soon' | 'unknown' | 'ok'
  text: string                   // "due in 500 km (about 03.01.2027, an estimate from 120 km a day)"
  km_left: number | null
  days_left: number | null
  due_km: number | null
  due_date: string | null
  estimated_date: string | null
}

export interface Vehicle {
  id: string
  type: 'truck_diesel' | 'van_diesel' | 'truck_ev' | 'van_ev'
  label: string
  driver: string
  status: string
  job_id: string | null
  health: number
  capacity: number
  unit: 'L' | 'kWh'
  fault: string | null
  lat: number | null             // null: a live vehicle that never sent a position
  lon: number | null
  gps?: Gps | null
  energy_pct: number | null      // null: a live vehicle whose tracker doesn't say it
  range_km: number | null
  service_due_km: number | null    // null: a live vehicle without a plan by km, or without a known odometer
  service_plans: ServicePlan[]     // most urgent first
  drive_today_h: number
  since_break_h: number
  hours: DriverHours
  odometer: number | null          // null: a live vehicle nobody gave an odometer reading for
  route: [number, number][]
  trip: Trip | null
  energy_stop: EnergyStop | null
  fuel_stop: string | null
  fuel_stop_sample: boolean
  route_source: RouteSource | null       // null: no route right now
  traffic_delay_min: number
  dims: { height_m: number; width_m: number; length_m: number; weight_kg: number; axles: number }
  speed_factor: number | null
  mine: boolean
  night_rest?: boolean          // on its 11 h night rest during a two-day order (status is "break")
}

export type RouteSource = 'tomtom' | 'here' | 'osrm' | 'fallback'

/** A routing or tile service today: requests used, our own daily limit (UTC day) and why it is not answering. */
export interface ProviderStatus {
  state: 'ok' | 'paused' | 'limit reached' | 'no key'
  reason: string
  used: number
  limit: number | null
}

export interface Job {
  id: string
  pickup: Place
  dropoff: Place
  weight: number
  cargo: string
  priority: 'urgent' | 'normal'
  status: 'pending' | 'assigned' | 'loading' | 'in_transit' | 'delivered'
  vehicle: string | null
  created: number
  window_end: number
  window_end_str: string
  customer?: string
  sample?: boolean              // made-up order from the demo tour, shown with a "Sample data" tag
  est_km: number
  late: boolean
  customer_notified: boolean
  hazmat?: boolean
  hold?: boolean
  price_eur?: number
  created_by?: string
  proof?: { receiver: string | null; signed: boolean; photos: number; damaged: boolean; note: string | null }
  photos?: { id: string; kind: string; bytes: number; at: string; by: string }[]   // delivery photos on the server
  multi_day?: boolean           // about 450 km or more: two driving days with an 11 h night rest
  plan?: TripPlan | null        // the two-day plan made when a vehicle was assigned
}

/** A two-day order planned within EU 561/2006 (backend hours.plan_trip, World.plan_for). */
export interface TripPlan {
  days: number
  breaks: number
  drive_h: number
  arrive_str: string
  kmh: number
  rule: string
  rest_start_str?: string
  rest_end_str?: string
  rest_min?: number
  rest_where?: string
}

export interface ApprovalOption { id: string; label: string; detail?: string; cost_eur?: number | null
  cost_state?: 'estimate' | 'unknown' }      // only a live company's breakdown

export interface Approval {
  id: string
  event: string
  title: string
  summary: string
  options: ApprovalOption[]
  recommended: string
  state: string
  created: string
  notes: Record<string, string>
  cost_eur?: number | null
  can_decide: boolean
  blocked_reason: string | null
}

export interface LogEntry {
  id: number
  t: string
  agent: string
  kind: string
  text: string
  model: string | null
}

export interface AiAction {
  id: string
  agent: string
  text: string
  t: string
  vehicles: string[]
  job: string | null
  decided?: 'auto' | 'approved'       // made on its own, or applied after a person approved it
  approval?: string | null
  state: 'done' | 'undone'
  reversible: boolean
  can_undo: boolean
  undone_by?: string
  instead?: string
  undone_at?: string
  undo_reason?: string | null
  kind?: string | null           // assign | reroute | service_trip | customer_notice
  redoable?: boolean             // after an Undo, Redo can put it back (if still possible)
  can_redo?: boolean
  redone_by?: string
  redone_at?: string
  redone?: string                // what Redo did
  redo_blocked?: string          // why the last Redo wasn't possible
}

/** Company memory: why someone undid an AI action (GET /api/memory). */
export interface MemoryItem { id: number; kind: string | null; agent: string; action: string; reason: string; ask_first: boolean; by: string | null; created_at: string }

export interface Kpi {
  delivered: number
  late: number
  km: number
  diesel_l: number | null
  kwh: number | null
  fuel_cost: number | null
  energy_cost: number | null
  co2_kg: number | null
  penalties: number | null
  repairs: number | null
  fuel_savings: number | null
  auto_decisions: number
  approvals_done: number
  llm_decisions: number
  on_time_pct: number
  total_cost: number | null
  cost_per_km: number | null
  revenue?: number
  profit?: number | null
  costs_known?: boolean          // false: a live company, nobody measures its costs. Missing: hidden from this role
}

export interface AgentStatus {
  mode: 'claude' | 'api' | 'rules'
  models: { orchestrator: string; specialist: string }
  calls: number
  errors: number
  last_error?: string | null
  usage?: { input_tokens: number; output_tokens: number; cost_usd: number }
}

/** A delivery hit by a problem (a breakdown, or a what-if that makes it late). */
export interface AffectedDelivery {
  id: string; pickup: string; dropoff: string; deadline: string
  cargo_on_board?: boolean; waiting_for_vehicle?: boolean; late_if_wait?: boolean; late_min_if_wait?: number | null
  late_min?: number
}
export interface ProblemFix {
  text: string; action?: 'approval' | 'assign' | null; id?: string; vehicle?: string; label?: string
  verified?: boolean; result?: string
}
/** "Needs you" problem card from /api/state: one per broken-down vehicle. */
export interface Problem {
  key: string; kind: 'breakdown'; vehicle: string; title: string; fault: string | null
  ready_at: string | null        // null: a live company, nobody knows it
  deliveries: AffectedDelivery[]; fix: ProblemFix | null
}

export interface FleetState {
  clock: string
  sim: number
  speed: number
  paused: boolean
  vehicles: Vehicle[]
  jobs: Job[]
  kpi: Kpi
  status_counts: Record<string, number>
  weather: { text: string; temp_c: number | null; wind_kmh: number | null; source: string }
  storm: { label: string; until: number } | null
  zones: { id: string; lat: number; lon: number; radius_km: number; label: string }[]
  approvals: Approval[]
  problems?: Problem[]
  log: LogEntry[]
  history: { t: string; cost?: number | null; delivered: number; late: number }[]
  prices: Record<string, number | string>
  routing: Record<string, number>
  map: { tomtom_tiles: boolean; attribution: string; provider: string; chain?: string[]
    providers?: Record<'tomtom' | 'tomtom_tiles' | 'here' | 'osrm', ProviderStatus> }
  agents: AgentStatus
  agent_roles: Record<string, string>
  key_required: boolean
  user: User
  me: { role: Role; trucks: string[] | null; approval_limit_eur: number | null; can_write: boolean; admin_name: string }
  company: { name: string; mode?: 'simulation' | 'live' }
  setup?: { finished: boolean; ready: boolean } | null      // the first-run setup; null for a simulation. ready: it has vehicles
  actions: AiAction[]
  ask_first?: string[]                       // AI action kinds that need approval ("Ask me first")
  action_kinds?: Record<string, string>      // kind -> label
  gtm_kpi: { leads: number; sent: number; replies: number; opens: number } | null
}
