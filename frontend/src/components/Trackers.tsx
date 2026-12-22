// GPS trackers of a live company (Settings, company admin only): a Mapon account, Teltonika devices, and how long the
// location history is kept. The key goes to the server once and never comes back. GET/POST /api/trackers...
import { useCallback, useEffect, useState } from 'react'
import { toast } from 'sonner'
import { api } from '@/lib/api'
import type { FleetState } from '@/lib/types'
import { Badge, Btn } from './fm'

interface Status {
  mode: 'simulation' | 'live'
  gateway: boolean
  location_days: number
  mapon: { connected: boolean; verified: boolean; problem: string | null; connected_by: string | null
    units: Record<string, string>; last_ok: string | null; error: string | null }
  teltonika: { verified: boolean; devices: { imei: string; vehicle: string; last: string | null }[] }
}
interface Unit { id: string; plate: string; name: string }

const field = 'min-h-10 rounded-[12px] border border-line bg-chip px-3 text-[14px] text-ink outline-none focus-visible:border-amber disabled:opacity-60'
const box = 'flex flex-col gap-3 rounded-[14px] border border-line p-4'
const when = (iso: string | null) => (iso ? new Date(iso).toLocaleString('en-GB', { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' }) : null)
const plain = (s: string) => s.toUpperCase().replace(/[^A-Z0-9]/g, '')
const text = (e: unknown) => (e instanceof Error ? e.message : String(e))
const NotVerified = () => <Badge tone="watch" title="Built from the official documentation, not tried with a real account or device yet">Not verified with a real account</Badge>

export function Trackers({ state }: { state: FleetState }) {
  const [s, setS] = useState<Status | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [key, setKey] = useState('')
  const [units, setUnits] = useState<Unit[] | null>(null)
  const [match, setMatch] = useState<Record<string, string>>({})
  const [imei, setImei] = useState('')
  const [vid, setVid] = useState('')
  const [days, setDays] = useState('')
  const [askOff, setAskOff] = useState(false)

  const load = useCallback(async () => {
    try {
      const d = await api<Status>('/api/trackers')
      setS(d)
      setDays(String(d.location_days ?? ''))
      setErr(null)
    } catch (e) { setErr(text(e)) }
  }, [])
  useEffect(() => { load() }, [load])

  /** One change: shows the server's plain reason if it is refused, then reads the status again. */
  async function change<T>(path: string, body: unknown, done: string): Promise<T | null> {
    setBusy(true); setErr(null)
    try {
      const r = await api<T>(path, body)
      toast.success(done)
      await load()
      return r
    } catch (e) { setErr(text(e)); return null }
    finally { setBusy(false) }
  }

  /** Mapon's vehicles, each with ours: what is saved, or the one with the same plate. */
  function show(found: Unit[], saved: Record<string, string>) {
    const free = state.vehicles.map(v => v.id).filter(id => !Object.values(saved).includes(id) && !s?.teltonika.devices.some(d => d.vehicle === id))
    setUnits(found)
    setMatch(Object.fromEntries(found.map(u => [u.id, saved[u.id] ?? free.find(id => plain(id) === plain(u.plate)) ?? ''])))
  }

  if (!s) return <p className={err ? 'text-[13px] text-act-text' : 'text-[13px] text-muted-ink'}>{err ? `Couldn't load the trackers: ${err}` : 'Loading…'}</p>
  if (s.mode === 'simulation')
    return <p className="text-[14px]"><b>This company is a simulation.</b> <span className="text-muted-ink">Its vehicles are made up and it can't take real GPS data. Real trackers need a live company; FleetMind support can create one.</span></p>

  const m = s.mapon
  const options = state.vehicles.map(v => <option key={v.id} value={v.id}>{v.id} · {v.driver}</option>)
  const matched = Object.keys(m.units).length

  return (
    <>
      {err && <p role="alert" className="rounded-[12px] bg-act-tint p-3 text-[13px] text-act-text">{err}</p>}
      <div className="grid items-start gap-4 lg:grid-cols-2">
        <div className={box}>
          <div className="flex flex-wrap items-center gap-2">
            <h3 className="text-[16px] font-extrabold">Mapon</h3>
            {m.connected && <Badge tone={m.error ? 'act' : 'good'}>{m.error ? 'Not answering' : 'Connected'}</Badge>}
            {!m.verified && <NotVerified />}
          </div>
          {m.problem && <p className="rounded-[12px] bg-watch-tint p-3 text-[13px] break-words text-watch-text">{m.problem}</p>}
          {m.connected && (
            <p className="text-[13px] text-muted-ink">
              {matched} {matched === 1 ? 'vehicle' : 'vehicles'} matched. {when(m.last_ok) ? `Last answer ${when(m.last_ok)}.` : 'No answer yet since the last start.'}
              {m.connected_by && ` Connected by ${m.connected_by}.`}
              {m.error && <b className="block text-act-text">{m.error}</b>}
            </p>
          )}
          <form className="flex flex-wrap items-end gap-2" onSubmit={async e => {
            e.preventDefault()
            const r = await change<{ units: Unit[] }>('/api/trackers/mapon', { key }, 'Mapon connected. Now match the vehicles.')
            setKey('')
            if (r) show(r.units, m.units)
          }}>
            <label className="flex min-w-[200px] flex-1 flex-col gap-1 text-[13px] font-bold">{m.connected ? 'New API key' : 'API key'}
              <input type="password" autoComplete="off" value={key} onChange={e => setKey(e.target.value)} maxLength={500} disabled={!!m.problem} className={field} />
              <span className="text-[12px] font-normal text-muted-ink">Stored encrypted. Nobody can read it back, only replace it.</span>
            </label>
            <Btn type="submit" tone={m.connected ? 'secondary' : 'primary'} disabled={busy || !key.trim() || !!m.problem}>{m.connected ? 'Replace key' : 'Connect'}</Btn>
          </form>
          {m.connected && !units && (
            <Btn disabled={busy} onClick={async () => {
              setBusy(true); setErr(null)
              try { show((await api<{ units: Unit[] }>('/api/trackers/mapon/units')).units, m.units) } catch (e) { setErr(text(e)) } finally { setBusy(false) }
            }}>Match vehicles</Btn>
          )}
          {m.connected && units && <>
            {units.length === 0 && <p className="text-[13px] text-muted-ink">This Mapon account has no vehicles.</p>}
            <ul className="scroll-thin flex max-h-80 flex-col gap-2 overflow-y-auto">
              {units.map(u => (
                <li key={u.id}>
                  <label className="flex items-center gap-3 text-[14px]">
                    <span className="min-w-0 flex-1 truncate"><b>{u.plate || u.id}</b> <span className="text-muted-ink">{u.name}</span></span>
                    <select className={field} value={match[u.id] ?? ''} onChange={e => setMatch(x => ({ ...x, [u.id]: e.target.value }))}>
                      <option value="">Not used</option>{options}
                    </select>
                  </label>
                </li>
              ))}
            </ul>
            <Btn tone="primary" className="self-end" disabled={busy}
              onClick={async () => { if (await change('/api/trackers/mapon/units', { units: match }, 'Vehicles matched')) setUnits(null) }}>Save matches</Btn>
          </>}
          {m.connected && (askOff ? (
            <div role="group" aria-label="Disconnect Mapon" className="flex flex-wrap items-center gap-2 text-[13px]">
              <span className="flex-1 font-bold">Disconnect and delete the key? Its vehicles then show no signal.</span>
              <Btn size="sm" onClick={() => setAskOff(false)}>Cancel</Btn>
              <Btn size="sm" tone="danger" disabled={busy} onClick={async () => { await change('/api/trackers/mapon/disconnect', {}, 'Mapon disconnected'); setAskOff(false); setUnits(null) }}>Disconnect</Btn>
            </div>
          ) : <Btn size="sm" tone="ghost" className="self-start" onClick={() => setAskOff(true)}>Disconnect Mapon</Btn>)}
        </div>

        <div className={box}>
          <div className="flex flex-wrap items-center gap-2">
            <h3 className="text-[16px] font-extrabold">Teltonika devices</h3>
            {!s.teltonika.verified && <NotVerified />}
          </div>
          {!s.gateway && <p className="rounded-[12px] bg-watch-tint p-3 text-[13px] text-watch-text">The Teltonika gateway isn't set up on this server yet, so devices can't report. You can add them already.</p>}
          {s.teltonika.devices.length === 0 && <p className="text-[13px] text-muted-ink">No devices yet.</p>}
          <ul className="flex flex-col gap-2">
            {s.teltonika.devices.map(d => (
              <li key={d.imei} className="flex flex-wrap items-center gap-3 rounded-[12px] bg-chip px-3 py-2 text-[14px]">
                <span className="min-w-0 flex-1"><b>{d.vehicle}</b> · {d.imei}<br />
                  <span className="text-[12px] text-muted-ink">{d.last ? `Last heard ${when(d.last)}` : 'Not heard yet'}</span></span>
                <Btn size="sm" tone="ghost" disabled={busy} aria-label={`Remove the device from ${d.vehicle}`}
                  onClick={() => change(`/api/trackers/teltonika/${encodeURIComponent(d.imei)}/remove`, {}, `Device removed from ${d.vehicle}`)}>Remove</Btn>
              </li>
            ))}
          </ul>
          <form className="flex flex-wrap items-end gap-2" onSubmit={async e => {
            e.preventDefault()
            if (await change('/api/trackers/teltonika', { imei, vehicle_id: vid }, `Device added to ${vid}`)) { setImei(''); setVid('') }
          }}>
            <label className="flex min-w-[170px] flex-1 flex-col gap-1 text-[13px] font-bold">IMEI, 15 digits
              <input inputMode="numeric" autoComplete="off" value={imei} onChange={e => setImei(e.target.value)} maxLength={24} className={field} />
            </label>
            <label className="flex flex-col gap-1 text-[13px] font-bold">Vehicle
              <select value={vid} onChange={e => setVid(e.target.value)} className={field}><option value="">Choose</option>{options}</select>
            </label>
            <Btn type="submit" disabled={busy || !imei.trim() || !vid}>Add device</Btn>
          </form>
        </div>
      </div>
      <form className="flex flex-wrap items-end gap-3" onSubmit={e => { e.preventDefault(); change('/api/settings', { location_days: Number(days) }, `Location history: ${days} days`) }}>
        <label className="flex flex-col gap-1 text-[13px] font-bold">Keep the location history for, days
          <input type="number" min={1} max={365} value={days} onChange={e => setDays(e.target.value)} className={field} />
        </label>
        <Btn type="submit" disabled={busy || !days || Number(days) === s.location_days}>Save days</Btn>
      </form>
    </>
  )
}
