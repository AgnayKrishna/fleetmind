// How the server is doing. StatusPage: for FleetMind staff, under Companies (GET /api/status). SystemLine: for a company
// admin, in Settings, only about their own company (GET /api/status/mine). Both only read.
// What the server logged about an error stays in English, so it can be found in the logs.
import { useCallback, useEffect, useState, type ReactNode } from 'react'
import { RefreshCw } from 'lucide-react'
import { dateTime, num, pick, t, tr } from '@/i18n'
import { api } from '@/lib/api'
import { Badge, Btn, Panel } from './fm'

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
const when = (iso: string | null | undefined) => iso ? dateTime(iso) : t.system.never
const errText = (e: unknown) => e instanceof Error ? e.message : String(e)
function duration(s: number) {
  const d = Math.floor(s / 86400), h = Math.floor(s / 3600) % 24, m = Math.floor(s / 60) % 60
  return d ? `${d} ${t.system.d} ${h} ${t.common.h}` : h ? `${h} ${t.common.h} ${m} ${t.common.min}` : `${m} ${t.common.min}`
}

const StateBadge = ({ state }: { state: string }) => <Badge tone={TONES[state] ?? 'watch'}>{pick(t.system.states, state) ?? state}</Badge>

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
  const m = t.system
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
    <Panel aria-label={m.title} className="flex shrink-0 flex-col gap-5 rounded-[18px] bg-[var(--fm-solid)] p-5">
      <div className="flex flex-wrap items-center gap-3">
        <h2 className="text-[18px] font-extrabold">{m.title}</h2>
        {d && <span className="text-[13px] text-muted-ink">{m.updated(when(d.at))}</span>}
        <Btn size="sm" className="ml-auto" onClick={load}><RefreshCw className="size-4" />{m.refresh}</Btn>
      </div>
      {err && <p role="alert" className="text-[13px] font-semibold text-act-text">{m.cantLoad(err)}</p>}
      {!d ? !err && <p className="text-[13px] text-muted-ink">{t.common.loading}</p> : <Details d={d} />}
    </Panel>
  )
}

function Details({ d }: { d: Status }) {
  const m = t.system
  const { database: db, backup: b, photos, server, errors } = d
  const used = server.memory_mb === null ? m.unknown : `${server.memory_mb} MB`
  const kindOf = (kind: string) => kind === 'Other' ? m.other : kind
  return (
    <>
      <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
        <Box title={m.database}>
          <Badge tone={db.ok ? 'good' : 'act'}>{db.ok ? m.answers(num(db.ms ?? 0)) : m.noAnswer}</Badge>
          {db.error && <span className="text-act-text">{db.error}</span>}
          <span className={db.version === db.newest ? 'text-muted-ink' : 'font-bold text-act-text'}>{m.schema(db.version ?? m.unknown, db.newest)}</span>
        </Box>
        <Box title={m.photos}>
          <Badge tone={photos.kind === 'bucket' ? 'good' : photos.kind === 'disk' ? 'watch' : 'act'}>
            {photos.kind === 'bucket' ? m.bucket : photos.kind === 'disk' ? m.disk : m.notSetUp}</Badge>
          <span className="text-muted-ink">{photos.kind === 'disk' ? m.diskHint : photos.problem && tr(photos.problem)}</span>
        </Box>
        <Box title={m.backup}>
          {!b ? <span>{m.unknown}</span> : <>
            {!b.enabled && <Badge tone="watch" className="rounded-[12px] whitespace-normal">{m.backupOff}</Badge>}
            <span>{m.lastBackup(when(b.last_success?.at))}{b.last_success && `, ${m.rows(b.last_success.rows, num(b.last_success.rows))}`}</span>
            {b.warning && <span className="text-watch-text">{tr(b.warning)}</span>}
            {b.last_failure && <span className="text-act-text">{m.lastFailure(when(b.last_failure.at), tr(b.last_failure.error))}</span>}
          </>}
        </Box>
        <Box title={m.server}>
          <span>{m.uptime(duration(server.uptime_s))}</span>
          <span>{m.memory(server.memory_mb !== null && server.memory_limit_mb !== null ? m.ofMost(used, `${server.memory_limit_mb} MB`) : used)}</span>
        </Box>
      </div>

      <Table title={m.services} hint={m.servicesHint} head={[m.service, m.state, m.today, m.lastOk, m.lastError]}
        rows={d.services.map(s => ({ key: s.name, cells: [
          <b>{pick(m.serviceNames, s.name) ?? s.name}</b>,
          <><StateBadge state={s.state} />{s.reason && <span className="block text-muted-ink">{tr(s.reason)}</span>}</>,
          s.used === null ? '' : s.limit === null ? s.used : m.ofMost(String(s.used), String(s.limit)),
          when(s.last_ok),
          s.last_error ? `${pick(t.logs.costs.outcomes, s.last_error.kind) ?? s.last_error.kind}, ${when(s.last_error.at)}` : m.none,
        ] }))} />

      <Table title={m.companies} head={[m.company, m.state, m.trackers, m.telegram]}
        rows={d.companies.map(c => ({ key: c.id, cells: [
          <b className="break-words">{c.name}</b>,
          <><StateBadge state={c.state} />{c.problem && <span className="block text-act-text">{c.problem}</span>}</>,
          c.problem ? m.unknown : !c.trackers ? m.sample : !c.trackers.mapon && !c.trackers.devices ? m.noTrackers : <>
            {[c.trackers.mapon && 'Mapon', c.trackers.devices > 0 && m.teltonika(c.trackers.devices)].filter(Boolean).join(' + ')},{' '}
            {m.lastSeen(when(c.trackers.last_seen))}
            {c.trackers.error && <span className="block text-act-text">{tr(c.trackers.error)}</span>}</>,
          c.telegram === null ? m.unknown : c.telegram ? m.on : m.off,
        ] }))} />

      {errors.total === 0 ? <div><h3 className="text-[15px] font-extrabold">{m.errors}</h3><p className="text-[13px] text-muted-ink">{m.noErrors}</p></div> : <>
        <Table title={`${m.errors}: ${errors.total}`} hint={errors.kinds.map(k => `${kindOf(k.kind)} × ${k.count}`).join(', ')}
          head={[m.time, m.what, m.where, m.request]}
          rows={errors.last.map((e, i) => ({ key: `${e.at}-${i}`, cells: [
            <span className="whitespace-nowrap">{when(e.at)}</span>,
            <><b>{kindOf(e.kind)}</b><span className="block text-muted-ink">{e.what}</span></>,
            <>{e.route && <span className="block">{e.route}</span>}<span className="break-all text-muted-ink">{e.place}</span></>,
            e.id ?? '',
          ] }))} />
      </>}
    </>
  )
}

/** Settings, one line at the bottom. If it can't be loaded it isn't shown: nothing here is needed to work. */
export function SystemLine() {
  const m = t.system.mine
  const [d, setD] = useState<Mine | null>(null)
  useEffect(() => { api<Mine>('/api/status/mine').then(setD).catch(() => setD(null)) }, [])
  if (!d) return null
  const gps = d.trackers
  const trackers = !gps ? m.sample : !gps.on ? m.notConnected : gps.last_seen ? t.system.lastSeen(when(gps.last_seen)) : m.seenNever
  const backup = !d.backup ? m.unknown : d.backup.last ? when(d.backup.last) : d.backup.on ? m.noBackup : m.off
  return (
    <p aria-label={m.label} className="px-2 text-[13px] text-muted-ink lg:col-span-2">
      <b className="text-ink">{m.title}</b>{' · '}{t.system.trackers}: {trackers}{' · '}{t.system.telegram}: {d.telegram ? m.on : m.off}
      {' · '}{m.backup}: {backup}
    </p>
  )
}
