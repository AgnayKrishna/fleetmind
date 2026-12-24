// Service reminders by km or by date, per vehicle: list, add, change, remove, "Done". The plans and their state come with
// /api/state; the server works out what is due. POST /api/service/... (a dispatcher: only for their own trucks).
import { useState, type ReactNode } from 'react'
import { Plus } from 'lucide-react'
import { toast } from 'sonner'
import { Dialog, DialogContent, DialogDescription, DialogTitle } from '@/components/ui/dialog'
import { api } from '@/lib/api'
import { upper } from '@/lib/fleet'
import type { FleetState, ServicePlan, Vehicle } from '@/lib/types'
import { cn } from '@/lib/utils'
import { Badge, Btn, Panel } from './fm'

const ORDER: ServicePlan['status'][] = ['overdue', 'due soon', 'unknown', 'ok']
const LABEL: Record<ServicePlan['status'], string> = { overdue: 'Overdue', 'due soon': 'Due soon', unknown: 'Not known', ok: 'OK' }
const TONE = { overdue: 'act', 'due soon': 'watch', unknown: 'neutral', ok: 'good' } as const
const field = 'min-h-10 w-full rounded-[12px] border border-line bg-chip px-3 text-[14px] text-ink outline-none focus-visible:border-amber disabled:opacity-60'
const errText = (e: unknown) => (e instanceof Error ? e.message : String(e))
const num = (s: string) => (s.trim() === '' ? null : Number(s))
export const km = (n: number) => `${n.toLocaleString('en-GB')} km`
/** 2026-12-31 -> 31.12.2026 */
export const showDate = (iso: string) => iso.split('-').reverse().join('.')

function Field({ label, hint, children }: { label: string; hint?: string; children: ReactNode }) {
  return (
    <label className="flex flex-col gap-1 text-[13px] font-bold">{label}{children}
      {hint && <span className="text-[12px] font-normal text-muted-ink">{hint}</span>}
    </label>
  )
}

const every = (p: ServicePlan) => p.fixed_date ? `On ${showDate(p.fixed_date)}`
  : `Every ${[p.every_km && km(p.every_km), p.every_months && `${p.every_months} months`].filter(Boolean).join(' or ')}`
const last = (p: ServicePlan) => [p.last_date && showDate(p.last_date), p.last_km != null && km(p.last_km)].filter(Boolean).join(', ') || '—'

/** Add or change one reminder. */
function PlanDialog({ vehicles, vehicle, plan, onClose, onSaved }: {
  vehicles: Vehicle[]; vehicle: string; plan: ServicePlan | null; onClose: () => void; onSaved: () => void
}) {
  const [vid, setVid] = useState(vehicle)
  const [byDate, setByDate] = useState(!!plan?.fixed_date)
  const [f, setF] = useState(() => {
    const s = (x: unknown) => (x == null ? '' : String(x))
    return { name: s(plan?.name), every_km: s(plan?.every_km), every_months: s(plan?.every_months), last_km: s(plan?.last_km), last_date: s(plan?.last_date),
      due_date: s(plan?.fixed_date), warn_km: s(plan?.warn_km), warn_days: s(plan?.warn_days) }
  })
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState<string | null>(null)
  const [askRemove, setAskRemove] = useState(false)
  const set = (k: keyof typeof f) => (e: { target: { value: string } }) => setF(x => ({ ...x, [k]: e.target.value }))

  async function send(path: string, body: unknown, done: string) {
    setBusy(true); setErr(null)
    try { await api(path, body); toast.success(done); onSaved(); onClose() }
    catch (e) { setErr(errText(e)) }
    finally { setBusy(false) }
  }
  const save = () => send(`/api/service/${encodeURIComponent(vid)}`, {
    id: plan?.id ?? null, name: f.name, last_date: f.last_date || null, warn_days: num(f.warn_days),
    ...(byDate ? { due_date: f.due_date || null, last_km: plan?.last_km ?? null }
      : { every_km: num(f.every_km), every_months: num(f.every_months), last_km: num(f.last_km), warn_km: num(f.warn_km) }),
  }, `Reminder saved for ${vid}`)
  const odo = vehicles.find(v => v.id === vid)?.odometer

  return (
    <Dialog open onOpenChange={o => { if (!o && !busy) onClose() }}>
      <DialogContent className="glass max-h-[92vh] max-w-[560px] overflow-y-auto rounded-[22px] border-0 p-6 text-ink sm:max-w-[560px]">
        <DialogTitle className="text-[20px] font-extrabold tracking-[-0.3px]">{plan ? `Change the reminder for ${vid}` : 'Add a service reminder'}</DialogTitle>
        <DialogDescription className="text-[13px] text-muted-ink">You see it here and in "Needs you" when it is due soon. FleetMind never books anything.</DialogDescription>
        <form className="flex flex-col gap-3" onSubmit={e => { e.preventDefault(); save() }}>
          <div className="grid gap-3 sm:grid-cols-2">
            <Field label="Vehicle">
              <select className={field} value={vid} disabled={!!plan} required onChange={e => setVid(e.target.value)}>
                <option value="">Choose</option>{vehicles.map(v => <option key={v.id} value={v.id}>{v.id} · {v.driver}</option>)}
              </select>
            </Field>
            <Field label="What">
              <input className={field} value={f.name} onChange={set('name')} maxLength={60} required list="service-names" placeholder="Oil change" />
              <datalist id="service-names">{['Oil change', 'Tyres', 'Brakes', 'Technical inspection', 'Insurance', 'Tachograph check'].map(x => <option key={x} value={x} />)}</datalist>
            </Field>
          </div>
          <div role="radiogroup" aria-label="When" className="flex flex-wrap gap-2">
            {([[false, 'Every so many km or months'], [true, 'On one date']] as const).map(([v, label]) => (
              <button key={label} type="button" role="radio" aria-checked={byDate === v} onClick={() => setByDate(v)}
                className={cn('min-h-9 rounded-full px-3.5 text-[13px] font-bold', byDate === v ? 'bg-ink text-[var(--fm-solid)]' : 'bg-chip text-ink')}>{label}</button>
            ))}
          </div>
          {byDate ? (
            <div className="grid gap-3 sm:grid-cols-2">
              <Field label="Date"><input type="date" className={field} value={f.due_date} onChange={set('due_date')} required /></Field>
              <Field label="Warn days before" hint="Empty: 30 days"><input type="number" min={0} className={field} value={f.warn_days} onChange={set('warn_days')} /></Field>
            </div>
          ) : (
            <div className="grid gap-3 sm:grid-cols-2">
              <Field label="Every, km"><input type="number" min={1} className={field} value={f.every_km} onChange={set('every_km')} placeholder="40000" /></Field>
              <Field label="Every, months" hint="With both, the first one counts."><input type="number" min={1} max={240} className={field} value={f.every_months} onChange={set('every_months')} placeholder="12" /></Field>
              <Field label="Last done at, km" hint={odo != null ? `Odometer now: ${km(odo)}` : vid ? 'The odometer isn’t known yet. Import a mileage file.' : undefined}>
                <input type="number" min={0} className={field} value={f.last_km} onChange={set('last_km')} /></Field>
              <Field label="Last done on"><input type="date" className={field} value={f.last_date} onChange={set('last_date')} /></Field>
              <Field label="Warn km before" hint="Empty: set for you"><input type="number" min={0} className={field} value={f.warn_km} onChange={set('warn_km')} /></Field>
              <Field label="Warn days before" hint="Empty: set for you"><input type="number" min={0} className={field} value={f.warn_days} onChange={set('warn_days')} /></Field>
            </div>
          )}
          {err && <p role="alert" className="text-[13px] font-bold text-act-text">{upper(err)}</p>}
          <div className="flex flex-wrap justify-end gap-2">
            {plan && (askRemove
              ? <Btn tone="danger" className="mr-auto" disabled={busy}
                  onClick={() => send(`/api/service/${encodeURIComponent(vid)}/${plan.id}/remove`, {}, `${plan.name} removed from ${vid}`)}>Yes, remove it</Btn>
              : <Btn tone="ghost" className="mr-auto" disabled={busy} onClick={() => setAskRemove(true)}>Remove</Btn>)}
            <Btn disabled={busy} onClick={onClose}>Cancel</Btn>
            <Btn tone="primary" type="submit" disabled={busy}>{busy ? 'Saving…' : 'Save'}</Btn>
          </div>
        </form>
      </DialogContent>
    </Dialog>
  )
}

/** The service was done: the countdown starts again. */
function DoneDialog({ v, plan, onClose, onSaved }: { v: Vehicle; plan: ServicePlan; onClose: () => void; onSaved: () => void }) {
  const [odo, setOdo] = useState(plan.every_km && v.odometer != null ? String(v.odometer) : '')
  const [date, setDate] = useState('')
  const [next, setNext] = useState('')
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState<string | null>(null)
  async function save() {
    setBusy(true); setErr(null)
    try {
      await api(`/api/service/${encodeURIComponent(v.id)}/${plan.id}/done`, { km: num(odo), date: date || null, next_date: next || null })
      toast.success(`${plan.name} of ${v.id} is done`)
      onSaved(); onClose()
    } catch (e) { setErr(errText(e)) }
    finally { setBusy(false) }
  }
  return (
    <Dialog open onOpenChange={o => { if (!o && !busy) onClose() }}>
      <DialogContent className="glass max-w-[440px] rounded-[22px] border-0 p-6 text-ink sm:max-w-[440px]">
        <DialogTitle className="text-[20px] font-extrabold tracking-[-0.3px]">{plan.name} of {v.id} is done</DialogTitle>
        <DialogDescription className="text-[13px] text-muted-ink">{plan.fixed_date ? 'Give the next date.' : 'The countdown starts again from here.'}</DialogDescription>
        <form className="flex flex-col gap-3" onSubmit={e => { e.preventDefault(); save() }}>
          <Field label="Done on" hint="Empty: today"><input type="date" className={field} value={date} onChange={e => setDate(e.target.value)} /></Field>
          {plan.fixed_date
            ? <Field label="Next date"><input type="date" className={field} value={next} required onChange={e => setNext(e.target.value)} /></Field>
            : <Field label={`Odometer at the service, km${plan.every_km ? '' : ' (optional)'}`}>
                <input type="number" min={0} className={field} value={odo} required={!!plan.every_km} onChange={e => setOdo(e.target.value)} /></Field>}
          {err && <p role="alert" className="text-[13px] font-bold text-act-text">{upper(err)}</p>}
          <div className="flex justify-end gap-2">
            <Btn disabled={busy} onClick={onClose}>Cancel</Btn>
            <Btn tone="primary" type="submit" disabled={busy}>{busy ? 'Saving…' : 'Mark as done'}</Btn>
          </div>
        </form>
      </DialogContent>
    </Dialog>
  )
}

export function ServiceReminders({ state, vehicle, canWrite, onChanged, onSelectVehicle }: {
  state: FleetState
  vehicle: string                 // '' = all of them
  canWrite: boolean
  onChanged: () => void
  onSelectVehicle: (id: string) => void
}) {
  const [all, setAll] = useState(false)
  const [edit, setEdit] = useState<{ vid: string; plan: ServicePlan | null } | null>(null)
  const [done, setDone] = useState<{ v: Vehicle; plan: ServicePlan } | null>(null)
  const rows = state.vehicles.filter(v => !vehicle || v.id === vehicle).flatMap(v => v.service_plans.map(p => ({ v, p })))
    .sort((a, b) => ORDER.indexOf(a.p.status) - ORDER.indexOf(b.p.status) || a.v.id.localeCompare(b.v.id))
  const due = rows.filter(r => r.p.status === 'overdue' || r.p.status === 'due soon')
  const shown = all || vehicle ? rows : due
  const mine = state.vehicles.filter(v => v.mine)

  return (
    <Panel aria-label="Service reminders" className="flex flex-col gap-3 rounded-[18px] bg-[var(--fm-solid)] p-5">
      <div className="flex flex-wrap items-center gap-2">
        <h2 className="mr-auto text-[18px] font-extrabold">Service reminders</h2>
        {!vehicle && (
          <div role="group" aria-label="Which reminders" className="flex gap-2">
            {([[false, `Due (${due.length})`], [true, `All (${rows.length})`]] as const).map(([v, label]) => (
              <button key={String(v)} aria-pressed={all === v} onClick={() => setAll(v)}
                className={cn('min-h-9 rounded-full px-3.5 text-[13px] font-bold focus-visible:outline-2 focus-visible:outline-amber', all === v ? 'bg-ink text-[var(--fm-solid)]' : 'bg-chip text-ink')}>{label}</button>
            ))}
          </div>
        )}
        {canWrite && mine.length > 0 && (
          <Btn size="sm" onClick={() => setEdit({ vid: mine.some(v => v.id === vehicle) ? vehicle : '', plan: null })}><Plus className="size-4" />Add reminder</Btn>
        )}
      </div>
      {shown.length === 0 && (
        <p className="rounded-[14px] bg-chip p-4 text-[14px]">
          {rows.length === 0 ? <><b>No reminders yet.</b> <span className="text-muted-ink">Add oil changes, inspections or insurance, by km or by date.</span></>
            : <><b>Nothing is due.</b> <span className="text-muted-ink">Press All to see the other reminders.</span></>}
        </p>
      )}
      {shown.length > 0 && (
        <div className="scroll-thin max-h-[420px] overflow-auto">
          {/* on a phone every reminder is a small card, so Done and Change are never off the screen */}
          <table className="w-full text-left text-[14px] max-sm:block sm:min-w-[760px]">
            <thead className="sticky top-0 bg-[var(--fm-solid)] text-[12px] text-muted-ink max-sm:sr-only">
              <tr>{['Vehicle', 'What', 'Status', 'When', 'Last done', ''].map((h, i) => <th key={i} className="px-2 py-2">{h || <span className="sr-only">Actions</span>}</th>)}</tr>
            </thead>
            <tbody className="max-sm:block">
              {shown.map(({ v, p }) => (
                <tr key={p.id} className="border-t border-line align-top max-sm:flex max-sm:flex-wrap max-sm:items-start max-sm:justify-between max-sm:py-2">
                  <td className="px-2 py-2.5"><button className="font-extrabold hover:underline focus-visible:outline-2 focus-visible:outline-amber" title={`Show ${v.id} on the map`} onClick={() => onSelectVehicle(v.id)}>{v.id}</button></td>
                  <td className="px-2 py-2.5"><b>{p.name}</b><br /><span className="text-[12px] text-muted-ink">{every(p)}</span></td>
                  <td className="px-2 py-2.5"><Badge tone={TONE[p.status]}>{LABEL[p.status]}</Badge></td>
                  <td className="px-2 py-2.5 max-sm:w-full max-sm:py-1">{upper(p.text)}</td>
                  <td className="px-2 py-2.5 whitespace-nowrap text-muted-ink"><span className="sm:hidden">Last done: </span>{last(p)}</td>
                  <td className="px-2 py-2.5">
                    {canWrite && v.mine && (
                      <div className="flex justify-end gap-1.5">
                        <Btn size="sm" onClick={() => setDone({ v, plan: p })} aria-label={`${p.name} of ${v.id} is done`}>Done</Btn>
                        <Btn size="sm" tone="ghost" onClick={() => setEdit({ vid: v.id, plan: p })} aria-label={`Change ${p.name} of ${v.id}`}>Change</Btn>
                      </div>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {edit && <PlanDialog vehicles={mine} vehicle={edit.vid} plan={edit.plan} onClose={() => setEdit(null)} onSaved={onChanged} />}
      {done && <DoneDialog v={done.v} plan={done.plan} onClose={() => setDone(null)} onSaved={onChanged} />}
    </Panel>
  )
}
