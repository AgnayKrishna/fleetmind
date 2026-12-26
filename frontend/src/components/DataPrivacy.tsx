// Data and privacy. DataPrivacy (Settings, company admin): how long data is kept, download everything of the company or of
// one driver, delete a driver. CompanyClosing (Companies page, FleetMind staff): disable, enable and delete a company.
// GET/POST /api/privacy..., POST /api/companies/{id}/disable|enable|delete. The server checks the role and the typed name again.
import { useCallback, useEffect, useState } from 'react'
import { Download } from 'lucide-react'
import { toast } from 'sonner'
import { pick, t, tr } from '@/i18n'
import { API, ApiError, api, authHeaders } from '@/lib/api'
import { ConfirmDialog, FormDialog } from './Dialogs'
import { Btn, Panel } from './fm'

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
  if (!res.ok) throw new ApiError(res.status, tr((await res.json().catch(() => ({}))).error || '') || t.common.error(res.status))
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
    <FormDialog title={t.privacy.deleteTitle(name)} help={help} submit={t.privacy.deleteForGood} danger onClose={onClose}
      onSubmit={async () => {
        if (blocked) throw new Error(blocked)
        if (!same(typed, name)) throw new Error(t.privacy.typeName(name))
        await onDelete(typed)
      }}>
      {notes.map(n => <p key={n} className="text-[13px] text-muted-ink">{n}</p>)}
      {blocked ? <p className="rounded-[12px] bg-watch-tint p-3 text-[13px] text-watch-text">{blocked}</p> : (
        <label className={label}><span className="break-words">{t.privacy.typeName(name)}</span>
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
    } catch (e) { setErr(t.privacy.cantLoad(errText(e))) }
  }, [loadDrivers])
  useEffect(() => { void load() }, [load])

  async function run(what: NonNullable<typeof busy>, work: () => Promise<void>, failed = (why: string) => why) {
    setBusy(what); setErr(null)
    try { await work() } catch (e) { setErr(failed(errText(e))) } finally { setBusy(null) }
  }
  const driver = drivers.find(d => d.username === who)
  const path = driver && `/api/privacy/drivers/${encodeURIComponent(driver.username)}`
  const now = periods?.find(p => p.what === 'locations')?.days

  return (
    <Panel aria-label={t.privacy.title} className="flex flex-col gap-4 rounded-[18px] bg-[var(--fm-solid)] p-5 lg:col-span-2">
      <div>
        <h2 className="text-[18px] font-extrabold">{t.privacy.title}</h2>
        <p className="mt-0.5 text-[13px] text-muted-ink">{t.privacy.help}</p>
      </div>
      {err && <p role="alert" className="text-[13px] font-semibold text-act-text">{err}</p>}
      {!periods ? !err && <p className="text-[13px] text-muted-ink">{t.common.loading}</p> : (
        <div className="grid items-start gap-4 lg:grid-cols-2">
          <div className={box}>
            <h3 className="text-[16px] font-extrabold">{t.privacy.keptTitle}</h3>
            <ul className="text-[14px]">
              {periods.map(p => (
                <li key={p.what} className="flex flex-wrap items-center justify-between gap-x-4 gap-y-1 border-b border-line py-2 last:border-0">
                  <span>{pick(t.privacy.what, p.what) ?? p.what}</span>
                  {p.what === 'locations' ? (
                    <form className="flex flex-wrap items-center gap-2" onSubmit={e => {
                      e.preventDefault()
                      void run('days', async () => { await api('/api/settings', { location_days: Number(days) }); toast.success(t.privacy.daysSaved); await load() })
                    }}>
                      <input type="number" min={1} max={365} required aria-label={t.privacy.locationDays} value={days}
                        onChange={e => setDays(e.target.value)} className={`${field} w-24`} />
                      <Btn type="submit" className="shrink-0" disabled={busy !== null || !days || Number(days) === now}>{t.common.save}</Btn>
                    </form>
                  ) : <span className="text-muted-ink">{p.days === null ? t.privacy.noLimit : p.days ? t.privacy.days(p.days) : t.privacy.soon}</span>}
                </li>
              ))}
            </ul>
            <p className="text-[13px] text-muted-ink">{t.privacy.keptHelp}</p>
          </div>

          <div className="flex flex-col gap-4">
            <div className={box}>
              <h3 className="text-[16px] font-extrabold">{t.privacy.exportTitle}</h3>
              <p className="text-[13px] text-muted-ink">{t.privacy.exportHelp}</p>
              <label className="flex min-h-11 items-center gap-3 text-[14px]">
                <input type="checkbox" checked={photos} onChange={e => setPhotos(e.target.checked)} className="size-5 accent-[var(--fm-amber)]" />{t.privacy.withPhotos}
              </label>
              <Btn className="self-start" disabled={busy !== null}
                onClick={() => run('company', () => save(`/api/privacy/export?photos=${photos}`, 'fleetmind-company.zip'), t.privacy.cantDownload)}>
                <Download className="size-4" />{busy === 'company' ? t.privacy.preparing : t.privacy.download}</Btn>
            </div>

            <div className={box}>
              <h3 className="text-[16px] font-extrabold">{t.privacy.driverTitle}</h3>
              <p className="text-[13px] text-muted-ink">{t.privacy.driverHelp}</p>
              {!drivers.length ? <p className="text-[13px]">{t.privacy.noDrivers}</p> : <>
                <label className={label}>{t.privacy.driver}
                  <select className={field} value={who} onFocus={() => { loadDrivers().catch(() => {}) }} onChange={e => setWho(e.target.value)}>
                    <option value="">{t.privacy.choose}</option>
                    {drivers.map(d => <option key={d.username} value={d.username}>
                      {d.name} ({[d.username, d.vehicle_id, d.status !== 'active' && t.privacy.disabled].filter(Boolean).join(', ')})</option>)}
                  </select>
                </label>
                <div className="flex flex-wrap gap-2">
                  <Btn disabled={busy !== null || !path} onClick={() => run('driver', () => save(`${path}/export`, 'fleetmind-driver.zip'), t.privacy.cantDownload)}>
                    <Download className="size-4" />{busy === 'driver' ? t.privacy.preparing : t.privacy.downloadDriver}</Btn>
                  <Btn tone="danger" disabled={busy !== null || !driver}
                    onClick={() => run('look', async () => { if (driver && path) setAsk({ driver, look: await api<Look>(path) }) })}>{t.privacy.deleteDriver}</Btn>
                </div>
              </>}
            </div>
          </div>
        </div>
      )}
      {ask && <DeleteDialog name={ask.driver.name} help={t.privacy.deleteHelp} blocked={ask.look.on_job && t.privacy.onJob(ask.look.on_job)}
        notes={[t.privacy.stays, t.privacy.shared, ...(ask.look.other_names.length ? [t.privacy.otherNames(ask.look.other_names.join(', '))] : [])]}
        onClose={() => setAsk(null)}
        onDelete={async confirm => {
          await api(`/api/privacy/drivers/${encodeURIComponent(ask.driver.username)}/delete`, { confirm })
          setAsk(null)
          setWho('')
          toast.success(t.privacy.deletedDriver)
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
      {c.status === 'deleting' && <span className="text-[13px] font-semibold text-act-text">{t.privacy.notFinished}</span>}
      {c.status === 'active' && <Btn className="px-3 text-[13px]" onClick={() => setAsk('disable')} aria-label={t.privacy.disableOf(c.name)}>{t.privacy.disable}</Btn>}
      {c.status === 'disabled' && <Btn className="px-3 text-[13px]" aria-label={t.privacy.enableOf(c.name)}
        onClick={() => post('enable').then(() => done(t.privacy.enabledDone(c.name))).catch(e => toast.error(errText(e)))}>{t.privacy.enable}</Btn>}
      {c.status !== 'active' && <Btn tone="danger" className="px-3 text-[13px]" onClick={() => setAsk('delete')} aria-label={t.privacy.deleteOf(c.name)}>{t.privacy.deleteCompany}</Btn>}
      {ask === 'disable' && <ConfirmDialog title={t.privacy.disableTitle(c.name)} help={t.privacy.disableHelp} confirm={t.privacy.disable} danger onClose={() => setAsk(null)}
        onConfirm={async () => { await post('disable'); done(t.privacy.disabledDone(c.name)) }} />}
      {ask === 'delete' && <DeleteDialog name={c.name} help={t.privacy.companyHelp} onClose={() => setAsk(null)}
        onDelete={async confirm => { await post('delete', { confirm }); done(t.privacy.deletedDone(c.name)) }} />}
    </div>
  )
}
