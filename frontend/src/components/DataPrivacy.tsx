// Data and privacy. DataPrivacy (Settings, company admin): how long data is kept, download everything of the company or of
// one driver, delete a driver. CompanyClosing (Companies page, FleetMind staff): disable, enable and delete a company.
// GET/POST /api/privacy..., POST /api/companies/{id}/disable|enable|delete. The server checks the role and the typed name again.
import { useCallback, useEffect, useState } from 'react'
import { Download } from 'lucide-react'
import { toast } from 'sonner'
import { API, ApiError, api, authHeaders } from '@/lib/api'
import { ConfirmDialog, FormDialog } from './Dialogs'
import { Btn, Panel } from './fm'

const TEXT = {
  title: 'Data and privacy',
  help: 'How long data is kept, and what to do when somebody asks for their data or wants it deleted.',
  loading: 'Loading…', loadError: "Couldn't load this:", status: (n: number) => `Error ${n}`,
  keptTitle: 'How long data is kept',
  keptHelp: 'Older data is deleted every night. Deleted data stays in the backups for about 8 weeks. The periods still need a lawyer’s check.',
  days: (n: number) => n === 1 ? '1 day' : `${n} days`, soon: 'Deleted once it is not needed', noLimit: 'Not deleted automatically',
  locationDays: 'Location history, days', saveDays: 'Save',daysSaved: 'Location history saved',
  what: {
    locations: 'Location history', photos: 'Delivery photos, receiver names and notes', login_addresses: 'Network addresses of sign-ins',
    audit_log: 'Activity log', ai_calls: 'List of AI calls', decisions: 'Decision log and report figures', sessions: 'Ended sign-ins',
    telegram: 'Telegram links of removed people', invoices: 'Invoices', orders: 'Orders, fuel cards and mileage', accounts: 'User accounts',
  } as Record<string, string>,
  exportTitle: 'All data of your company',
  exportHelp: 'A ZIP file with every table, also with prices. No passwords or keys. Keep it safe.',
  withPhotos: 'With delivery photos', download: 'Download', preparing: 'Preparing…', downloadError: "Couldn't download the file:",
  driverTitle: 'One driver', driver: 'Driver', choose: 'Choose a driver', noDrivers: 'There are no driver accounts.', disabled: 'disabled',
  driverHelp: 'Download what FleetMind has about a driver, or delete the driver for good.',
  downloadDriver: 'Download their data', deleteDriver: 'Delete this driver',
  deleteTitle: (name: string) => `Delete ${name}?`,
  deleteHelp: 'This can’t be undone. Their account, phone number, licence, Telegram link, messages and location history are deleted.',
  stays: 'Orders, invoices and delivery photos stay, without their name.',
  shared: 'If another driver uses the same vehicle, the location history of that time goes for both.',
  otherNames: (n: string) => `These names on the same vehicle stay, because it isn’t certain whose they are: ${n}.`,
  onJob: (id: string) => `Their vehicle is on order ${id}. Wait until it is delivered.`,
  typeName: (name: string) => `Type the name to confirm: ${name}`, deleteForGood: 'Delete for good', deletedDriver: 'The driver is deleted',
  disable: 'Disable', enable: 'Enable', deleteCompany: 'Delete',
  disableTitle: (name: string) => `Disable ${name}?`, disableHelp: 'Everybody in this company is signed out and can’t sign in. Nothing is deleted, and you can enable it again.',
  companyHelp: 'This can’t be undone. All users, orders, invoices, photos and settings of this company are deleted. If its admin still needs a copy of the data, enable it again first.',
  disabledDone: (name: string) => `${name} is disabled`, enabledDone: (name: string) => `${name} is active again`, deletedDone: (name: string) => `${name} is deleted`,
  notFinished: 'The deletion didn’t finish. Delete it again.',
}

interface Period { what: string; days: number | null }
interface Driver { username: string; name: string; role: string; status: string; vehicle_id: string | null }
interface Look { other_names: string[]; on_job: string | null }

const field = 'min-h-11 w-full rounded-[12px] border border-line bg-chip px-3 text-[16px] text-ink outline-none focus-visible:border-amber'
const label = 'flex flex-col gap-1 text-[13px] font-bold'
const box = 'flex flex-col gap-3 rounded-[14px] border border-line p-4'
const errText = (e: unknown) => e instanceof Error ? e.message : String(e)
const same = (a: string, b: string) => a.trim().split(/\s+/).join(' ') === b.trim().split(/\s+/).join(' ')

async function save(path: string, name: string) {
  const res = await fetch(API + path, { headers: authHeaders() })
  if (!res.ok) throw new ApiError(res.status, (await res.json().catch(() => ({}))).error || TEXT.status(res.status))
  const a = document.createElement('a')
  a.href = URL.createObjectURL(await res.blob())
  a.download = name
  a.click()
  setTimeout(() => URL.revokeObjectURL(a.href), 1000)
}

/** Deleting for good: the button only works once the name is typed exactly. */
function DeleteDialog({ name, help, notes = [], blocked, onClose, onDelete }: {
  name: string; help: string; notes?: string[]; blocked?: string | null; onClose: () => void; onDelete: (typed: string) => Promise<void>
}) {
  const [typed, setTyped] = useState('')
  return (
    <FormDialog title={TEXT.deleteTitle(name)} help={help} submit={TEXT.deleteForGood} danger onClose={onClose}
      onSubmit={async () => {
        if (blocked) throw new Error(blocked)
        if (!same(typed, name)) throw new Error(TEXT.typeName(name))
        await onDelete(typed)
      }}>
      {notes.map(n => <p key={n} className="text-[13px] text-muted-ink">{n}</p>)}
      {blocked ? <p className="rounded-[12px] bg-watch-tint p-3 text-[13px] text-watch-text">{blocked}</p> : (
        <label className={label}><span className="break-words">{TEXT.typeName(name)}</span>
          <input className={field} value={typed} onChange={e => setTyped(e.target.value)} required autoFocus autoComplete="off" spellCheck={false} />
        </label>
      )}
    </FormDialog>
  )
}

/** onDeleted: the page's list of users has changed. */
export function DataPrivacy({ onDeleted }: { onDeleted?: () => void }) {
  const [periods, setPeriods] = useState<Period[] | null>(null)
  const [drivers, setDrivers] = useState<Driver[]>([])
  const [days, setDays] = useState('')
  const [err, setErr] = useState<string | null>(null)
  const [busy, setBusy] = useState<'days' | 'company' | 'driver' | 'look' | null>(null)
  const [photos, setPhotos] = useState(true)
  const [who, setWho] = useState('')
  const [ask, setAsk] = useState<{ driver: Driver; look: Look } | null>(null)

  const loadDrivers = useCallback(() => api<{ users: Driver[] }>('/api/users').then(d => setDrivers(d.users.filter(u => u.role === 'driver'))), [])
  const load = useCallback(async () => {
    try {
      const d = await api<{ location_days: number; periods: Period[] }>('/api/privacy')
      setPeriods(d.periods)
      setDays(String(d.location_days))
      await loadDrivers()
      setErr(null)
    } catch (e) { setErr(`${TEXT.loadError} ${errText(e)}`) }
  }, [loadDrivers])
  useEffect(() => { void load() }, [load])

  async function run(what: NonNullable<typeof busy>, work: () => Promise<void>, prefix = '') {
    setBusy(what); setErr(null)
    try { await work() } catch (e) { setErr(`${prefix} ${errText(e)}`.trim()) } finally { setBusy(null) }
  }
  const driver = drivers.find(d => d.username === who)
  const path = driver && `/api/privacy/drivers/${encodeURIComponent(driver.username)}`
  const now = periods?.find(p => p.what === 'locations')?.days

  return (
    <Panel aria-label={TEXT.title} className="flex flex-col gap-4 rounded-[18px] bg-[var(--fm-solid)] p-5 lg:col-span-2">
      <div>
        <h2 className="text-[18px] font-extrabold">{TEXT.title}</h2>
        <p className="mt-0.5 text-[13px] text-muted-ink">{TEXT.help}</p>
      </div>
      {err && <p role="alert" className="text-[13px] font-semibold text-act-text">{err}</p>}
      {!periods ? !err && <p className="text-[13px] text-muted-ink">{TEXT.loading}</p> : (
        <div className="grid items-start gap-4 lg:grid-cols-2">
          <div className={box}>
            <h3 className="text-[16px] font-extrabold">{TEXT.keptTitle}</h3>
            <ul className="text-[14px]">
              {periods.map(p => (
                <li key={p.what} className="flex flex-wrap items-center justify-between gap-x-4 gap-y-1 border-b border-line py-2 last:border-0">
                  <span>{TEXT.what[p.what] ?? p.what}</span>
                  {p.what === 'locations' ? (
                    <form className="flex items-center gap-2" onSubmit={e => {
                      e.preventDefault()
                      void run('days', async () => { await api('/api/settings', { location_days: Number(days) }); toast.success(TEXT.daysSaved); await load() })
                    }}>
                      <input type="number" min={1} max={365} required aria-label={TEXT.locationDays} value={days}
                        onChange={e => setDays(e.target.value)} className={`${field} w-24`} />
                      <Btn type="submit" disabled={busy !== null || !days || Number(days) === now}>{TEXT.saveDays}</Btn>
                    </form>
                  ) : <span className="text-muted-ink">{p.days === null ? TEXT.noLimit : p.days ? TEXT.days(p.days) : TEXT.soon}</span>}
                </li>
              ))}
            </ul>
            <p className="text-[13px] text-muted-ink">{TEXT.keptHelp}</p>
          </div>

          <div className="flex flex-col gap-4">
            <div className={box}>
              <h3 className="text-[16px] font-extrabold">{TEXT.exportTitle}</h3>
              <p className="text-[13px] text-muted-ink">{TEXT.exportHelp}</p>
              <label className="flex min-h-11 items-center gap-3 text-[14px]">
                <input type="checkbox" checked={photos} onChange={e => setPhotos(e.target.checked)} className="size-5 accent-[var(--fm-amber)]" />{TEXT.withPhotos}
              </label>
              <Btn className="self-start" disabled={busy !== null}
                onClick={() => run('company', () => save(`/api/privacy/export?photos=${photos}`, 'fleetmind-company.zip'), TEXT.downloadError)}>
                <Download className="size-4" />{busy === 'company' ? TEXT.preparing : TEXT.download}</Btn>
            </div>

            <div className={box}>
              <h3 className="text-[16px] font-extrabold">{TEXT.driverTitle}</h3>
              <p className="text-[13px] text-muted-ink">{TEXT.driverHelp}</p>
              {!drivers.length ? <p className="text-[13px]">{TEXT.noDrivers}</p> : <>
                <label className={label}>{TEXT.driver}
                  <select className={field} value={who} onFocus={() => { loadDrivers().catch(() => {}) }} onChange={e => setWho(e.target.value)}>
                    <option value="">{TEXT.choose}</option>
                    {drivers.map(d => <option key={d.username} value={d.username}>
                      {d.name} ({[d.username, d.vehicle_id, d.status !== 'active' && TEXT.disabled].filter(Boolean).join(', ')})</option>)}
                  </select>
                </label>
                <div className="flex flex-wrap gap-2">
                  <Btn disabled={busy !== null || !path} onClick={() => run('driver', () => save(`${path}/export`, 'fleetmind-driver.zip'), TEXT.downloadError)}>
                    <Download className="size-4" />{busy === 'driver' ? TEXT.preparing : TEXT.downloadDriver}</Btn>
                  <Btn tone="danger" disabled={busy !== null || !driver}
                    onClick={() => run('look', async () => { if (driver && path) setAsk({ driver, look: await api<Look>(path) }) })}>{TEXT.deleteDriver}</Btn>
                </div>
              </>}
            </div>
          </div>
        </div>
      )}
      {ask && <DeleteDialog name={ask.driver.name} help={TEXT.deleteHelp} blocked={ask.look.on_job && TEXT.onJob(ask.look.on_job)}
        notes={[TEXT.stays, TEXT.shared, ...(ask.look.other_names.length ? [TEXT.otherNames(ask.look.other_names.join(', '))] : [])]}
        onClose={() => setAsk(null)}
        onDelete={async confirm => {
          await api(`/api/privacy/drivers/${encodeURIComponent(ask.driver.username)}/delete`, { confirm })
          setAsk(null)
          setWho('')
          toast.success(TEXT.deletedDriver)
          await load()
          onDeleted?.()
        }} />}
    </Panel>
  )
}

/** The buttons of one company in the staff's list. Not for the demo company, nor the one being viewed: the server refuses those. */
export function CompanyClosing({ company: c, onChanged }: { company: { id: string; name: string; status: string }; onChanged: () => void }) {
  const [ask, setAsk] = useState<'disable' | 'delete' | null>(null)
  const post = (what: string, body = {}) => api(`/api/companies/${encodeURIComponent(c.id)}/${what}`, body)
  function done(text: string) {
    setAsk(null)
    toast.success(text)
    onChanged()
  }
  return (
    <div className="flex flex-wrap items-center gap-2">
      {c.status === 'deleting' && <span className="text-[13px] font-semibold text-act-text">{TEXT.notFinished}</span>}
      {c.status === 'active' && <Btn className="px-3 text-[13px]" onClick={() => setAsk('disable')} aria-label={`${TEXT.disable} ${c.name}`}>{TEXT.disable}</Btn>}
      {c.status === 'disabled' && <Btn className="px-3 text-[13px]" aria-label={`${TEXT.enable} ${c.name}`}
        onClick={() => post('enable').then(() => done(TEXT.enabledDone(c.name))).catch(e => toast.error(errText(e)))}>{TEXT.enable}</Btn>}
      {c.status !== 'active' && <Btn tone="danger" className="px-3 text-[13px]" onClick={() => setAsk('delete')} aria-label={`${TEXT.deleteCompany} ${c.name}`}>{TEXT.deleteCompany}</Btn>}
      {ask === 'disable' && <ConfirmDialog title={TEXT.disableTitle(c.name)} help={TEXT.disableHelp} confirm={TEXT.disable} danger onClose={() => setAsk(null)}
        onConfirm={async () => { await post('disable'); done(TEXT.disabledDone(c.name)) }} />}
      {ask === 'delete' && <DeleteDialog name={c.name} help={TEXT.companyHelp} onClose={() => setAsk(null)}
        onDelete={async confirm => { await post('delete', { confirm }); done(TEXT.deletedDone(c.name)) }} />}
    </div>
  )
}
