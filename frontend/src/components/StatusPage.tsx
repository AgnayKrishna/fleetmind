// How the server is doing. StatusPage: for FleetMind staff, under Companies (GET /api/status). SystemLine: for a company
// admin, in Settings, only about their own company (GET /api/status/mine). Both only read.
import { useCallback, useEffect, useState, type ReactNode } from 'react'
import { RefreshCw } from 'lucide-react'
import { api } from '@/lib/api'
import { Badge, Btn, Panel } from './fm'

const TEXT = {
  title: 'System status', refresh: 'Refresh', loading: 'Loading…', failed: "Couldn't load the system status:",
  updated: 'Updated', never: 'never', unknown: 'Not known now', off: 'Off', on: 'On', none: 'None',
  database: 'Database', answers: 'Answers', noAnswer: "Doesn't answer", schema: 'Schema version', newest: 'newest',
  photos: 'Photo storage', bucket: 'Private bucket', disk: "This server's disk", notSetUp: 'Set up wrong',
  diskHint: 'Photos can be lost when the server is replaced.',
  backup: 'Backup', lastBackup: 'Last good backup', lastFailure: 'Last failure', rows: 'rows', backupOff: 'The daily backup is off',
  server: 'Server', uptime: 'Running for', memory: 'Memory', of: 'of', days: 'd', hours: 'h', minutes: 'min',
  services: 'Outside services', servicesHint: 'From the last real requests since the start. Opening this page asks them nothing.',
  service: 'Service', state: 'State', today: 'Requests today', lastOk: 'Last success', lastError: 'Last error',
  companies: 'Companies', company: 'Company', trackers: 'GPS trackers', telegram: 'Telegram', lastSeen: 'last seen',
  sample: 'sample fleet', noTrackers: 'Not connected', devices: 'devices',
  errors: 'Errors since the start', noErrors: 'No errors.', time: 'Time', what: 'What', where: 'Where', request: 'Request number',
  mineTitle: 'System', mineLabel: 'System status of your company', mineBackup: 'Last backup', mineNoBackup: 'none yet',
  seenNever: 'connected, nothing received yet', mineSample: 'not used by a sample fleet',
  serviceNames: { tomtom: 'TomTom routes', tomtom_tiles: 'TomTom map', here: 'HERE routes', osrm: 'OSRM routes', weather: 'Weather',
    claude: 'Claude', telegram: 'Telegram' } as Record<string, string>,
  states: { on: 'On', off: 'Off', paused: 'Paused', 'limit reached': 'Limit reached', running: 'Running', stopped: 'Stopped',
    replaced: 'Being updated' } as Record<string, string>,
}

interface Status {
  at: string
  database: { ok: boolean; ms: number | null; version: string | null; newest: string; error: string | null }
  photos: { kind: 'bucket' | 'disk' | null; problem: string | null }
  backup: { enabled: boolean; warning: string | null; last_success: { at: string; bytes: number; rows: number } | null
    last_failure: { at: string; error: string } | null } | null
  services: { name: string; state: string; reason: string; used: number | null; limit: number | null; last_ok: string | null
    last_error: { at: string; kind: string } | null }[]
  companies: { id: string; name: string; mode: string; state: string; telegram: boolean | null; problem: string | null
    trackers: { mapon: boolean; devices: number; last_seen: string | null; error: string | null } | null }[]
  server: { uptime_s: number; memory_mb: number | null; memory_limit_mb: number | null }
  errors: { total: number; kinds: { kind: string; count: number }[]
    last: { at: string; what: string; kind: string; place: string; id: string | null; route: string | null }[] }
}
interface Mine {
  telegram: boolean
  trackers: { on: boolean; last_seen: string | null } | null
  backup: { on: boolean; last: string | null } | null
}

const TONES: Record<string, 'good' | 'watch' | 'act' | 'neutral'> = { on: 'good', running: 'good', off: 'neutral', stopped: 'act' }
const when = (iso: string | null | undefined) => iso
  ? new Date(iso).toLocaleString('en-GB', { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' }) : TEXT.never
const errText = (e: unknown) => e instanceof Error ? e.message : String(e)
function duration(s: number) {
  const d = Math.floor(s / 86400), h = Math.floor(s / 3600) % 24, m = Math.floor(s / 60) % 60
  return d ? `${d} ${TEXT.days} ${h} ${TEXT.hours}` : h ? `${h} ${TEXT.hours} ${m} ${TEXT.minutes}` : `${m} ${TEXT.minutes}`
}

const StateBadge = ({ state }: { state: string }) => <Badge tone={TONES[state] ?? 'watch'}>{TEXT.states[state] ?? state}</Badge>

function Box({ title, children }: { title: string; children: ReactNode }) {
  return (
    <div className="flex min-w-0 flex-col items-start gap-1 rounded-[14px] border border-line p-4 text-[13px] break-words">
      <h3 className="text-[15px] font-extrabold">{title}</h3>
      {children}
    </div>
  )
}

function Table({ title, hint, head, rows }: { title: string; hint?: string; head: string[]; rows: { key: string; cells: ReactNode[] }[] }) {
  return (
    <div>
      <h3 className="text-[15px] font-extrabold">{title}</h3>
      {hint && <p className="text-[13px] text-muted-ink">{hint}</p>}
      <div role="region" aria-label={title} tabIndex={0} className="scroll-thin max-h-96 overflow-auto">
        <table className="w-full text-left text-[13px]">
          <thead><tr>{head.map(h => <th key={h} scope="col" className="py-2 pr-4 font-bold whitespace-nowrap text-muted-ink">{h}</th>)}</tr></thead>
          <tbody>
            {rows.map(r => <tr key={r.key} className="border-t border-line align-top">{r.cells.map((c, i) => <td key={i} className="py-2 pr-4">{c}</td>)}</tr>)}
          </tbody>
        </table>
      </div>
    </div>
  )
}

export function StatusPage() {
  const [d, setD] = useState<Status | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const load = useCallback(() => {
    api<Status>('/api/status').then(x => { setD(x); setErr(null) }).catch(e => setErr(errText(e)))
  }, [])
  useEffect(() => {
    load()
    const timer = setInterval(() => { if (!document.hidden) load() }, 30_000)
    return () => clearInterval(timer)
  }, [load])

  return (
    <Panel aria-label={TEXT.title} className="flex shrink-0 flex-col gap-5 rounded-[18px] bg-[var(--fm-solid)] p-5">
      <div className="flex flex-wrap items-center gap-3">
        <h2 className="text-[18px] font-extrabold">{TEXT.title}</h2>
        {d && <span className="text-[13px] text-muted-ink">{TEXT.updated} {when(d.at)}</span>}
        <Btn size="sm" className="ml-auto" onClick={load}><RefreshCw className="size-4" />{TEXT.refresh}</Btn>
      </div>
      {err && <p role="alert" className="text-[13px] font-semibold text-act-text">{TEXT.failed} {err}</p>}
      {!d ? !err && <p className="text-[13px] text-muted-ink">{TEXT.loading}</p> : <Details d={d} />}
    </Panel>
  )
}

function Details({ d }: { d: Status }) {
  const { database: db, backup: b, photos, server, errors } = d
  return (
    <>
      <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
        <Box title={TEXT.database}>
          <Badge tone={db.ok ? 'good' : 'act'}>{db.ok ? `${TEXT.answers}, ${db.ms} ms` : TEXT.noAnswer}</Badge>
          {db.error && <span className="text-act-text">{db.error}</span>}
          <span className={db.version === db.newest ? 'text-muted-ink' : 'font-bold text-act-text'}>
            {TEXT.schema} {db.version ?? TEXT.unknown}, {TEXT.newest} {db.newest}</span>
        </Box>
        <Box title={TEXT.photos}>
          <Badge tone={photos.kind === 'bucket' ? 'good' : photos.kind === 'disk' ? 'watch' : 'act'}>
            {photos.kind === 'bucket' ? TEXT.bucket : photos.kind === 'disk' ? TEXT.disk : TEXT.notSetUp}</Badge>
          <span className="text-muted-ink">{photos.kind === 'disk' ? TEXT.diskHint : photos.problem}</span>
        </Box>
        <Box title={TEXT.backup}>
          {!b ? <span>{TEXT.unknown}</span> : <>
            {!b.enabled && <Badge tone="watch">{TEXT.backupOff}</Badge>}
            <span>{TEXT.lastBackup}: {when(b.last_success?.at)}{b.last_success && `, ${b.last_success.rows.toLocaleString('en-GB')} ${TEXT.rows}`}</span>
            {b.warning && <span className="text-watch-text">{b.warning}</span>}
            {b.last_failure && <span className="text-act-text">{TEXT.lastFailure}: {when(b.last_failure.at)}, {b.last_failure.error}</span>}
          </>}
        </Box>
        <Box title={TEXT.server}>
          <span>{TEXT.uptime} {duration(server.uptime_s)}</span>
          <span>{TEXT.memory}: {server.memory_mb === null ? TEXT.unknown : `${server.memory_mb} MB`}
            {server.memory_mb !== null && server.memory_limit_mb !== null && ` ${TEXT.of} ${server.memory_limit_mb} MB`}</span>
        </Box>
      </div>

      <Table title={TEXT.services} hint={TEXT.servicesHint} head={[TEXT.service, TEXT.state, TEXT.today, TEXT.lastOk, TEXT.lastError]}
        rows={d.services.map(s => ({ key: s.name, cells: [
          <b>{TEXT.serviceNames[s.name] ?? s.name}</b>,
          <><StateBadge state={s.state} />{s.reason && <span className="block text-muted-ink">{s.reason}</span>}</>,
          s.used === null ? '' : s.limit === null ? s.used : `${s.used} ${TEXT.of} ${s.limit}`,
          when(s.last_ok),
          s.last_error ? `${s.last_error.kind}, ${when(s.last_error.at)}` : TEXT.none,
        ] }))} />

      <Table title={TEXT.companies} head={[TEXT.company, TEXT.state, TEXT.trackers, TEXT.telegram]}
        rows={d.companies.map(c => ({ key: c.id, cells: [
          <b className="break-words">{c.name}</b>,
          <><StateBadge state={c.state} />{c.problem && <span className="block text-act-text">{c.problem}</span>}</>,
          c.problem ? TEXT.unknown : !c.trackers ? TEXT.sample : !c.trackers.mapon && !c.trackers.devices ? TEXT.noTrackers : <>
            {[c.trackers.mapon && 'Mapon', c.trackers.devices > 0 && `Teltonika, ${c.trackers.devices} ${TEXT.devices}`].filter(Boolean).join(' + ')},{' '}
            {TEXT.lastSeen} {when(c.trackers.last_seen)}
            {c.trackers.error && <span className="block text-act-text">{c.trackers.error}</span>}</>,
          c.telegram === null ? TEXT.unknown : c.telegram ? TEXT.on : TEXT.off,
        ] }))} />

      {errors.total === 0 ? <div><h3 className="text-[15px] font-extrabold">{TEXT.errors}</h3><p className="text-[13px] text-muted-ink">{TEXT.noErrors}</p></div> : <>
        <Table title={`${TEXT.errors}: ${errors.total}`} hint={errors.kinds.map(k => `${k.kind} × ${k.count}`).join(', ')}
          head={[TEXT.time, TEXT.what, TEXT.where, TEXT.request]}
          rows={errors.last.map((e, i) => ({ key: `${e.at}-${i}`, cells: [
            <span className="whitespace-nowrap">{when(e.at)}</span>,
            <><b>{e.kind}</b><span className="block text-muted-ink">{e.what}</span></>,
            <>{e.route && <span className="block">{e.route}</span>}<span className="break-all text-muted-ink">{e.place}</span></>,
            e.id ?? '',
          ] }))} />
      </>}
    </>
  )
}

/** Settings, one line at the bottom. If it can't be loaded it isn't shown: nothing here is needed to work. */
export function SystemLine() {
  const [m, setM] = useState<Mine | null>(null)
  useEffect(() => { api<Mine>('/api/status/mine').then(setM).catch(() => setM(null)) }, [])
  if (!m) return null
  const t = m.trackers
  const trackers = !t ? TEXT.mineSample : !t.on ? TEXT.noTrackers.toLowerCase() : t.last_seen ? `${TEXT.lastSeen} ${when(t.last_seen)}` : TEXT.seenNever
  const backup = !m.backup ? TEXT.unknown.toLowerCase() : m.backup.last ? when(m.backup.last) : m.backup.on ? TEXT.mineNoBackup : TEXT.off.toLowerCase()
  return (
    <p aria-label={TEXT.mineLabel} className="px-2 text-[13px] text-muted-ink lg:col-span-2">
      <b className="text-ink">{TEXT.mineTitle}</b>{' · '}{TEXT.trackers}: {trackers}{' · '}{TEXT.telegram}: {(m.telegram ? TEXT.on : TEXT.off).toLowerCase()}
      {' · '}{TEXT.mineBackup}: {backup}
    </p>
  )
}
