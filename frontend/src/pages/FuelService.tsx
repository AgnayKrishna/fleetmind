// Fuel and service: the reminders, and what the imported fuel card and mileage files say. GET /api/fuel, /api/fuel/imports.
// Only the company admin gets money from the server and can import or undo; everyone else sees litres and km.
import { useCallback, useEffect, useState, type ReactNode } from 'react'
import { FileUp } from 'lucide-react'
import { toast } from 'sonner'
import { FuelImportDialog } from '@/components/FuelImport'
import { km, ServiceReminders, showDate } from '@/components/ServiceReminders'
import { Badge, Btn, Panel, SampleTag } from '@/components/fm'
import { api } from '@/lib/api'
import { can } from '@/lib/fleet'
import type { FleetState } from '@/lib/types'
import { cn } from '@/lib/utils'

interface Purchase {
  key: string; vehicle_id: string; date: string; time: string | null; category: string; product: string | null
  quantity: number | null; unit: string | null; amount?: number | null; currency?: string | null; refund: boolean
  station: string | null; card_last4: string | null; odometer_km: number | null
}
interface Totals {
  vehicle_id: string; fills: number; litres: number | null; kwh: number | null; km: number | null
  l_per_100km: number | null; kwh_per_100km: number | null; warning: string | null; reasons: Record<string, string>
  costs?: Record<string, number>; other_costs?: Record<string, number>; cost_per_km?: number | null; currency?: string | null
}
interface Fuel {
  start: string; end: string; sample: boolean; total: number; rows: Purchase[]; vehicles: Totals[]
  readings: { vehicle_id: string; date: string; time: string | null; km: number }[]
}
interface Import {
  id: string; kind: 'fuel' | 'mileage'; filename: string; rows: number; duplicates: number; refused: number; sample: boolean
  created_by: string | null; created_at: string; undone_by: string | null; undone_at: string | null
}
type Tab = 'vehicles' | 'purchases' | 'mileage' | 'files'

const TABS: [Tab, string][] = [['vehicles', 'Per vehicle'], ['purchases', 'Purchases'], ['mileage', 'Mileage'], ['files', 'Imported files']]
const CATEGORIES: [string, string][] = [['', 'Everything'], ['fuel', 'Fuel'], ['adblue', 'AdBlue'], ['wash', 'Washing'], ['toll', 'Tolls'], ['other', 'Other']]
const PAGE = 100
const field = 'min-h-10 rounded-[12px] border border-line bg-chip px-3 text-[14px] text-ink outline-none focus-visible:border-amber'
const text = (e: unknown) => (e instanceof Error ? e.message : String(e))
const money = (costs?: Record<string, number>) => Object.entries(costs ?? {}).map(([c, x]) => `${x.toFixed(2)} ${c}`).join(' + ')

function Table({ head, children }: { head: string[]; children: ReactNode }) {
  return (
    <div className="scroll-thin max-h-[520px] overflow-auto">
      <table className={cn('w-full text-left text-[14px] [&_td]:px-2 [&_td]:py-2 [&_th]:px-2 [&_th]:py-2', head.length > 5 && 'min-w-[720px]')}>
        <thead className="sticky top-0 bg-[var(--fm-solid)] text-[12px] text-muted-ink"><tr>{head.map(h => <th key={h}>{h}</th>)}</tr></thead>
        <tbody className="[&>tr]:border-t [&>tr]:border-line">{children}</tbody>
      </table>
    </div>
  )
}

/** A number the server could work out, or a dash with the reason why not. */
function Value({ x, why }: { x: string | null | undefined; why?: string }) {
  return x ? <>{x}</> : <span className="text-muted-ink" title={why}>—{why && <span className="sr-only"> {why}</span>}</span>
}

export function FuelServicePage({ state, vehicle, onVehicle, onChanged, onSelectVehicle }: {
  state: FleetState
  vehicle: string                           // '' = all vehicles
  onVehicle: (id: string) => void
  onChanged: () => void
  onSelectVehicle: (id: string) => void
}) {
  const admin = can.admin(state.me.role)
  const [tab, setTab] = useState<Tab>('vehicles')
  const [period, setPeriod] = useState({ start: '', end: '' })      // empty: the last 90 days
  const [category, setCategory] = useState('')
  const [offset, setOffset] = useState(0)
  const [data, setData] = useState<Fuel | null>(null)
  const [files, setFiles] = useState<Import[]>([])
  const [err, setErr] = useState<string | null>(null)
  const [version, setVersion] = useState(0)                          // read again after an import or an undo
  const [open, setOpen] = useState(false)
  const [askUndo, setAskUndo] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  useEffect(() => { setOffset(0) }, [vehicle, period, category])
  useEffect(() => {
    let old = false
    const q = new URLSearchParams({ limit: String(PAGE), offset: String(offset) })
    for (const [k, v] of Object.entries({ ...period, vehicle, category })) if (v) q.set(k, v)
    Promise.all([api<Fuel>(`/api/fuel?${q}`), api<{ imports: Import[] }>('/api/fuel/imports')])
      .then(([d, i]) => { if (!old) { setData(d); setFiles(i.imports); setErr(null) } })
      .catch(e => { if (!old) setErr(text(e)) })
    return () => { old = true }
  }, [vehicle, period, category, offset, version])
  const changed = useCallback(() => { setVersion(v => v + 1); onChanged() }, [onChanged])

  async function undo(f: Import) {
    setBusy(true)
    try {
      await api(`/api/fuel/imports/${encodeURIComponent(f.id)}/undo`, {})
      toast.success(`The ${f.rows} rows of ${f.filename} are gone`)
      changed()
    } catch (e) { toast.error(text(e)) }
    finally { setBusy(false); setAskUndo(null) }
  }

  const empty = data && !files.some(f => !f.undone_at)
  return (
    <div className="flex min-h-0 flex-1 flex-col gap-5 overflow-y-auto pb-2">
      <div className="flex flex-wrap items-center gap-3">
        <h1 className="text-[26px] font-extrabold tracking-[-0.4px]">Fuel and service</h1>
        {data?.sample && files.length > 0 && <SampleTag />}
        <label className="ml-auto flex items-center gap-2 text-[13px] font-bold">Vehicle
          <select className={field} value={vehicle} onChange={e => onVehicle(e.target.value)}>
            <option value="">All vehicles</option>{state.vehicles.map(v => <option key={v.id} value={v.id}>{v.id} · {v.driver}</option>)}
          </select>
        </label>
        {admin && <Btn tone="primary" onClick={() => setOpen(true)}><FileUp className="size-4" />Import fuel or mileage</Btn>}
      </div>
      {admin && <FuelImportDialog open={open} onClose={() => setOpen(false)} onSaved={changed} />}

      <ServiceReminders state={state} vehicle={vehicle} canWrite={can.write(state.me.role)} onChanged={onChanged} onSelectVehicle={onSelectVehicle} />

      <Panel aria-label="Fuel and mileage" className="flex flex-col gap-3 rounded-[18px] bg-[var(--fm-solid)] p-5">
        <div className="flex flex-wrap items-end gap-3">
          <h2 className="mr-auto text-[18px] font-extrabold">Fuel and mileage</h2>
          {tab !== 'files' && <>
            <label className="flex flex-col gap-1 text-[12px] font-bold">From
              <input type="date" className={field} value={period.start || data?.start || ''} onChange={e => setPeriod({ start: e.target.value, end: period.end })} /></label>
            <label className="flex flex-col gap-1 text-[12px] font-bold">To
              <input type="date" className={field} value={period.end || data?.end || ''} onChange={e => setPeriod({ start: period.start, end: e.target.value })} /></label>
          </>}
        </div>
        <div role="group" aria-label="What to show" className="flex flex-wrap gap-2">
          {TABS.map(([id, label]) => (
            <button key={id} aria-pressed={tab === id} onClick={() => setTab(id)}
              className={cn('min-h-9 rounded-full px-3.5 text-[13px] font-bold focus-visible:outline-2 focus-visible:outline-amber', tab === id ? 'bg-ink text-[var(--fm-solid)]' : 'bg-chip text-ink')}>{label}</button>
          ))}
        </div>
        {err && <p role="alert" className="rounded-[12px] bg-act-tint p-3 text-[13px] text-act-text">Couldn't load the fuel data: {err}</p>}
        {!data && !err && <p className="text-[13px] text-muted-ink">Loading…</p>}
        {empty && tab !== 'files' && (
          <p className="rounded-[14px] bg-chip p-4 text-[14px]"><b>Nothing imported yet.</b> <span className="text-muted-ink">
            {admin ? 'Import the file from your fuel card company, or a list of odometer readings.' : `${state.me.admin_name} can import fuel card and mileage files.`}</span></p>
        )}
        {data && !empty && tab === 'vehicles' && (data.vehicles.length === 0 ? <p className="text-[14px] text-muted-ink">Nothing in this period.</p> : (
          <Table head={['Vehicle', 'Fills', 'Fuel', 'Distance', 'Per 100 km', ...(admin ? ['Fuel cost', 'Other costs', 'Fuel per km'] : [])]}>
            {data.vehicles.map(v => {
              const used = [v.litres != null && `${v.litres} L`, v.kwh != null && `${v.kwh} kWh`].filter(Boolean).join(' + ')
              const per = [v.l_per_100km != null && `${v.l_per_100km} L`, v.kwh_per_100km != null && `${v.kwh_per_100km} kWh`].filter(Boolean).join(' + ')
              return (
                <tr key={v.vehicle_id}>
                  <td className="font-extrabold">{v.vehicle_id}</td>
                  <td>{v.fills}</td>
                  <td><Value x={used} why={v.reasons.litres} /></td>
                  <td><Value x={v.km == null ? null : km(v.km)} why={v.reasons.km} /></td>
                  <td><Value x={per} why={v.reasons.l_per_100km} />{v.warning && <> <Badge tone="watch" title={v.warning}>Check<span className="sr-only">: {v.warning}</span></Badge></>}</td>
                  {admin && <>
                    <td><Value x={money(v.costs)} why={v.reasons.cost} /></td>
                    <td><Value x={money(v.other_costs)} /></td>
                    <td><Value x={v.cost_per_km == null ? null : `${v.cost_per_km.toFixed(3)} ${v.currency}`} why={v.reasons.cost_per_km} /></td>
                  </>}
                </tr>
              )
            })}
          </Table>
        ))}
        {data && !empty && tab === 'purchases' && <>
          <label className="flex items-center gap-2 text-[13px] font-bold">Show
            <select className={field} value={category} onChange={e => setCategory(e.target.value)}>{CATEGORIES.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select>
          </label>
          {data.rows.length === 0 ? <p className="text-[14px] text-muted-ink">Nothing in this period.</p> : (
            <Table head={['Date', 'Vehicle', 'Product', 'Quantity', ...(admin ? ['Amount'] : []), 'Station', 'Card', 'Odometer']}>
              {data.rows.map(r => (
                <tr key={r.key}>
                  <td className="whitespace-nowrap">{showDate(r.date)} {r.time?.slice(0, 5)}</td>
                  <td className="font-extrabold">{r.vehicle_id}</td>
                  <td>{r.product ?? CATEGORIES.find(c => c[0] === r.category)?.[1]} {r.refund && <Badge>Refund</Badge>}</td>
                  <td>{r.quantity == null ? '—' : `${r.quantity} ${r.unit ?? ''}`}</td>
                  {admin && <td>{r.amount == null ? '—' : `${r.amount.toFixed(2)} ${r.currency ?? ''}`}</td>}
                  <td>{r.station ?? '—'}</td>
                  <td>{r.card_last4 ? `…${r.card_last4}` : '—'}</td>
                  <td>{r.odometer_km == null ? '—' : km(r.odometer_km)}</td>
                </tr>
              ))}
            </Table>
          )}
          {data.total > PAGE && (
            <div className="flex items-center justify-end gap-2 text-[13px]">
              <span className="text-muted-ink">{offset + 1} to {Math.min(offset + PAGE, data.total)} of {data.total}</span>
              <Btn size="sm" disabled={offset === 0} onClick={() => setOffset(o => Math.max(0, o - PAGE))}>Newer</Btn>
              <Btn size="sm" disabled={offset + PAGE >= data.total} onClick={() => setOffset(o => o + PAGE)}>Older</Btn>
            </div>
          )}
        </>}
        {data && !empty && tab === 'mileage' && (data.readings.length === 0 ? <p className="text-[14px] text-muted-ink">No odometer readings in this period.</p> : (
          <Table head={['Date', 'Vehicle', 'Odometer']}>
            {data.readings.map((r, i) => (
              <tr key={i}>
                <td className="whitespace-nowrap">{showDate(r.date)} {r.time?.slice(0, 5)}</td><td className="font-extrabold">{r.vehicle_id}</td><td>{km(r.km)}</td>
              </tr>
            ))}
          </Table>
        ))}
        {data && tab === 'files' && (files.length === 0 ? <p className="text-[14px] text-muted-ink">No files yet.</p> : (
          <Table head={['File', 'What', 'Rows', 'Already there', 'Left out', 'Imported', ...(admin ? ['Undo'] : [])]}>
            {files.map(f => (
              <tr key={f.id} className={cn(f.undone_at && 'text-muted-ink')}>
                <td className="font-bold break-all">{f.filename}</td>
                <td>{f.kind === 'fuel' ? 'Fuel card' : 'Mileage'}</td>
                <td>{f.rows}</td><td>{f.duplicates}</td><td>{f.refused}</td>
                <td>{new Date(f.created_at).toLocaleDateString('en-GB')}{f.created_by && `, ${f.created_by}`}</td>
                {admin && (
                  <td>{f.undone_at ? <Badge title={f.undone_by ?? undefined}>Undone</Badge>
                    : askUndo === f.id ? (
                      <span className="flex gap-1.5">
                        <Btn size="sm" tone="danger" disabled={busy} onClick={() => undo(f)}>Take its rows out</Btn>
                        <Btn size="sm" tone="ghost" disabled={busy} onClick={() => setAskUndo(null)}>Cancel</Btn>
                      </span>
                    ) : <Btn size="sm" tone="ghost" aria-label={`Undo the import of ${f.filename}`} onClick={() => setAskUndo(f.id)}>Undo</Btn>}</td>
                )}
              </tr>
            ))}
          </Table>
        ))}
      </Panel>
    </div>
  )
}
