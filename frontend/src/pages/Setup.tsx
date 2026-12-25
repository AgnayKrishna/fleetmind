// The first-run setup of a new live company (company admin only): details, depots, vehicles, drivers, users, tracker, done.
// What is done comes from the real data (GET /api/setup, "guide"), so it can be left at any step and opened again from
// Settings. Only the depot and the vehicle can't be skipped: without them no order can be planned.
import { useCallback, useEffect, useRef, useState } from 'react'
import { Check, FileUp, Plus, Trash2 } from 'lucide-react'
import { toast } from 'sonner'
import { t, useLang } from '@/i18n'
import { api } from '@/lib/api'
import type { FleetState } from '@/lib/types'
import { cn } from '@/lib/utils'
import { ConfirmDialog } from '@/components/Dialogs'
import { AddDialog, Field, field, type Kind } from '@/components/SetupForms'
import { SetupImportDialog } from '@/components/SetupImport'
import { Trackers } from '@/components/Trackers'
import { Users } from '@/components/Users'
import { Badge, Btn, Panel } from '@/components/fm'

type StepId = 'company' | 'depots' | 'vehicles' | 'drivers' | 'users' | 'tracker'
interface Guide {
  finished: boolean
  missing: ('depots' | 'vehicles')[]
  company_missing: (typeof DETAILS)[number][]
  steps: { id: StepId; count: number; done: boolean; required: boolean; skipped: boolean }[]
  depots: { key: string; name: string; lat: number | null; lon: number | null; own: boolean }[]
  vehicles: { id: string; type: keyof typeof t.common.type; home: string; driver: string | null; capacity_kg: number; own: boolean }[]
  drivers: { name: string; vehicle_id: string | null; phone: string | null; licence: string | null }[]
}
const DETAILS = ['company_name', 'company_reg_no', 'company_address', 'company_vat_no'] as const
const errText = (e: unknown) => e instanceof Error ? e.message : String(e)

export function SetupPage({ state, me, onChanged, onLeave }: { state: FleetState; me: string; onChanged: () => void; onLeave: () => void }) {
  useLang()
  const m = t.setup
  const [g, setG] = useState<Guide | null>(null)
  const [at, setAt] = useState<StepId | 'done' | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [adding, setAdding] = useState<Kind | null>(null)
  const [removing, setRemoving] = useState<{ kind: Kind; id: string; name: string } | null>(null)
  const [file, setFile] = useState(false)
  const heading = useRef<HTMLHeadingElement>(null)

  const load = useCallback(async () => {
    try {
      const guide = (await api<{ guide: Guide }>('/api/setup')).guide
      setG(guide)
      setAt(old => old ?? guide.steps.find(s => !s.done && !s.skipped)?.id ?? 'done')      // where they left off
      setErr(null)
    } catch (e) { setErr(errText(e)) }
  }, [])
  useEffect(() => { void load() }, [load])
  useEffect(() => {                                     // Users and Trackers save by themselves
    if (at !== 'users' && at !== 'tracker') return
    const timer = window.setInterval(load, 4000)
    return () => window.clearInterval(timer)
  }, [at, load])
  const changed = () => { void load(); onChanged() }

  if (!g || !at) return <p role={err ? 'alert' : undefined} className={cn('p-4 text-[14px]', err ? 'text-act-text' : 'text-muted-ink')}>{err ? m.cantLoad(err) : t.common.loading}</p>
  const all = [...g.steps.map(s => s.id), 'done' as const]
  const n = all.indexOf(at), step = g.steps.find(s => s.id === at)
  function go(to: StepId | 'done') { setErr(null); setAt(to); void load(); heading.current?.focus() }

  async function post(path: string, body: unknown = {}) {
    setBusy(true); setErr(null)
    try { setG((await api<{ guide: Guide }>(path, body)).guide); return true }
    catch (e) { setErr(errText(e)); return false }
    finally { setBusy(false) }
  }
  async function skip() { if (step && (step.done || await post('/api/setup/skip', { step: at, skip: true }))) go(all[n + 1]) }
  async function finish() {
    if (g!.finished) return onLeave()
    if (await post('/api/setup/finish')) { toast.success(t.setup.finished); onChanged(); onLeave() }
  }

  const row = (kind: Kind, id: string, name: string, about: string, own: boolean) => (
    <li key={id} className="flex items-center gap-3 border-t border-line py-2">
      <div className="min-w-0 flex-1"><b className="text-[15px] break-words">{name}</b><div className="text-[13px] break-words text-muted-ink">{about}</div></div>
      {own && <button onClick={() => setRemoving({ kind, id, name })} aria-label={m.removeOf(name)}
        className="grid size-11 shrink-0 place-items-center rounded-[12px] text-muted-ink hover:bg-chip focus-visible:outline-2 focus-visible:outline-amber"><Trash2 className="size-4" /></button>}
    </li>
  )
  const list = (kind: Kind, add: string, empty: string, rows: React.ReactNode[], can = true) => <>
    <div className="flex flex-wrap gap-2.5">
      <Btn tone="primary" disabled={!can} onClick={() => setAdding(kind)}><Plus className="size-4" />{add}</Btn>
      <Btn tone="outline" onClick={() => setFile(true)}><FileUp className="size-4" />{m.fromFile}</Btn>
    </div>
    {rows.length ? <ul>{rows}</ul> : <p className="text-[14px] text-muted-ink">{can ? empty : m.depotFirst}</p>}
  </>
  const open = g.steps.filter(s => !s.done && !s.required)

  return (
    <div className="scroll-thin min-h-0 flex-1 overflow-y-auto pb-4">
      <div className="mx-auto flex max-w-[860px] flex-col gap-4">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="min-w-[220px] flex-1">
            <h1 className="text-[24px] font-extrabold tracking-[-0.4px]">{m.title}</h1>
            <p className="text-[14px] text-muted-ink">{m.intro}</p>
          </div>
          {!g.finished && at !== 'done' && <Btn onClick={onLeave}>{m.later}</Btn>}
        </div>

        <nav aria-label={m.title}>
          <ol className="flex flex-wrap gap-2">
            {all.map((id, i) => {
              const s = g.steps.find(x => x.id === id), done = id === 'done' ? g.finished : !!s?.done
              return (
                <li key={id}>
                  <button onClick={() => go(id)} aria-current={id === at ? 'step' : undefined}
                    className={cn('flex min-h-11 items-center gap-2 rounded-full px-3.5 text-[13px] font-bold focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-amber',
                      id === at ? 'bg-ink text-[var(--fm-solid)]' : 'bg-[var(--fm-solid)] text-ink shadow-[inset_0_0_0_1px_var(--fm-line)]')}>
                    <span className={cn('grid size-5 place-items-center rounded-full text-[11px] font-extrabold', done ? 'bg-good-tint text-good-text' : id === at ? 'bg-[var(--fm-solid)] text-ink' : 'bg-chip text-ink')} aria-hidden="true">
                      {done ? <Check className="size-3.5" /> : i + 1}</span>
                    <span className={cn(id !== at && 'max-sm:sr-only')}>{m.steps[id]}</span>
                    {done && <span className="sr-only">({m.isDone})</span>}{s?.skipped && <span className="sr-only">({m.isSkipped})</span>}
                  </button>
                </li>
              )
            })}
          </ol>
        </nav>

        <Panel className="flex flex-col gap-4 rounded-[18px] bg-[var(--fm-solid)] p-5">
          <div>
            <div className="flex flex-wrap items-center gap-2 text-[13px] font-bold text-muted-ink">{m.stepOf(n + 1, all.length)}
              {step?.done ? <Badge tone="good">{m.isDone}</Badge> : step?.required ? <Badge tone="watch">{m.isNeeded}</Badge> : step?.skipped && <Badge>{m.isSkipped}</Badge>}</div>
            <h2 ref={heading} tabIndex={-1} className="text-[20px] font-extrabold outline-none">{at !== 'done' ? m.steps[at] : g.missing.length ? m.notReady : m.readyTitle}</h2>
            {at !== 'done' && <p className="mt-0.5 text-[14px] text-[var(--fm-park-text)]">{m.help[at]}</p>}
          </div>

          {at === 'company' && <Details missing={g.company_missing} onSaved={() => { onChanged(); go('depots') }} />}
          {at === 'depots' && list('depots', m.addDepot, m.noDepots,
            g.depots.map(d => row('depots', d.key, d.name, d.lat != null ? `${d.lat}, ${d.lon}` : '', d.own)))}
          {at === 'vehicles' && list('vehicles', m.addVehicle, m.noVehicles,
            g.vehicles.map(v => row('vehicles', v.id, v.id, [t.common.type[v.type], v.home, v.driver ?? m.noDriver].join(' · '), v.own)), g.depots.length > 0)}
          {at === 'drivers' && list('drivers', m.addDriver, m.noDrivers,
            g.drivers.map(d => row('drivers', d.name, d.name, [d.vehicle_id ?? m.noVehicle, d.phone, d.licence].filter(Boolean).join(' · '), true)))}
          {at === 'users' && <Users state={state} me={me} />}
          {at === 'tracker' && <Trackers state={state} />}
          {at === 'done' && (g.missing.length ? <>
            <p className="text-[15px]">{m.stillNeeds}</p>
            <div className="flex flex-wrap gap-2.5">{g.missing.map(k => <Btn key={k} tone="primary" onClick={() => go(k)}>{k === 'depots' ? m.addDepot : m.addVehicle}</Btn>)}</div>
          </> : <>
            <p className="text-[15px] leading-[1.5]">{m.readyText}</p>
            {!g.steps.find(s => s.id === 'tracker')?.done && <p className="rounded-[12px] bg-watch-tint p-3 text-[14px] text-watch-text">{m.noTracker}</p>}
            {open.length > 0 && <p className="text-[14px] text-muted-ink">{m.openLater} {open.map(s => m.steps[s.id]).join(', ')}</p>}
          </>)}

          {step?.required && !step.done && <p className="text-[13px] text-muted-ink">{m.needed}</p>}
          {err && <p role="alert" className="text-[14px] font-semibold text-act-text">{err}</p>}
          <div className="flex flex-wrap justify-between gap-2.5 border-t border-line pt-4">
            <Btn size="lg" disabled={n === 0 || busy} onClick={() => go(all[n - 1])}>{t.common.back}</Btn>
            {at === 'done' ? <Btn size="lg" tone="primary" disabled={busy || g.missing.length > 0} onClick={finish}>{g.finished ? m.toMap : m.finish}</Btn>
              : step?.done ? <Btn size="lg" tone={at === 'company' ? 'secondary' : 'primary'} onClick={() => go(all[n + 1])}>{m.next}</Btn>
              : !step?.required && <Btn size="lg" disabled={busy} onClick={skip}>{m.skip}</Btn>}
          </div>
        </Panel>
      </div>

      {adding && <AddDialog kind={adding} depots={g.depots} vehicles={g.vehicles} onClose={() => setAdding(null)} onAdded={() => { setAdding(null); changed() }} />}
      {removing && <ConfirmDialog title={m.askRemove(removing.name)} help={m.removeHelp} confirm={t.common.remove} danger onClose={() => setRemoving(null)}
        onConfirm={async () => {
          await api('/api/setup/remove', { kind: removing.kind, id: removing.id })
          toast.success(t.setup.removed(removing.name))
          setRemoving(null)
          changed()
        }} />}
      <SetupImportDialog open={file} start={at === 'depots' || at === 'drivers' ? at : 'vehicles'} onClose={() => { setFile(false); changed() }} />
    </div>
  )
}

/** The seller's details for invoices; the same settings as on the Settings page. */
function Details({ missing, onSaved }: { missing: Guide['company_missing']; onSaved: () => void }) {
  const s = t.settings
  const LABEL = { company_name: s.companyName, company_reg_no: s.regNo, company_address: s.address, company_vat_no: s.vatNo }
  const HINT = { company_name: undefined, company_reg_no: s.regHint, company_address: undefined, company_vat_no: s.vatHint }
  const MAX = { company_name: 80, company_reg_no: 20, company_address: 200, company_vat_no: 20 }
  const [v, setV] = useState<Record<string, string> | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  useEffect(() => {
    api<{ settings: Record<string, unknown> }>('/api/settings')
      .then(d => setV(Object.fromEntries(DETAILS.map(k => [k, String(d.settings[k] ?? '')])))).catch(e => setErr(errText(e)))
  }, [])
  if (!v) return <p className={cn('text-[14px]', err ? 'text-act-text' : 'text-muted-ink')}>{err ?? t.common.loading}</p>
  return (
    <form className="flex flex-col gap-4" onSubmit={async e => {
      e.preventDefault()
      setBusy(true); setErr(null)
      try { await api('/api/settings', v); toast.success(t.settings.detailsSaved); onSaved() } catch (x) { setErr(errText(x)) } finally { setBusy(false) }
    }}>
      <div className="grid gap-3 sm:grid-cols-2">
        {DETAILS.map(k => (
          <Field key={k} label={LABEL[k]} hint={HINT[k]}>
            <input className={field} value={v[k]} maxLength={MAX[k]} required={k === 'company_name'} onChange={e => setV({ ...v, [k]: e.target.value })} /></Field>
        ))}
      </div>
      {missing.length > 0 && <p className="text-[13px] text-muted-ink">{t.setup.missingDetails(missing.map(k => LABEL[k]).join(', '))}</p>}
      {err && <p role="alert" className="text-[14px] font-semibold text-act-text">{err}</p>}
      <Btn type="submit" tone="primary" size="lg" className="self-start" disabled={busy}>{busy ? t.common.saving : t.setup.saveNext}</Btn>
    </form>
  )
}
