// Companies on this server (super admin only): create one, make its first admin, reset an admin who is locked out, and
// choose which one to look at. Everything else inside a company is read only for FleetMind staff.
import { useCallback, useEffect, useState } from 'react'
import { Plus } from 'lucide-react'
import { toast } from 'sonner'
import { t } from '@/i18n'
import { api } from '@/lib/api'
import { Badge, Btn, Panel } from '@/components/fm'
import { AiCosts } from '@/components/AiCosts'
import { AuditLog } from '@/components/AuditLog'
import { CompanyClosing } from '@/components/DataPrivacy'
import { ConfirmDialog, FormDialog, TemporaryPasswordDialog, type NewPassword } from '@/components/Dialogs'
import { StatusPage } from '@/components/StatusPage'

interface Admin { username: string; name: string; status: string }
interface Company { id: string; name: string; mode: string; status: string; users: number; admins: Admin[] }
type Answer = { user: { username: string; name: string }; temporary_password: string }

const field = 'min-h-11 w-full rounded-[12px] border border-line bg-chip px-3 text-[16px] text-ink outline-none focus-visible:border-amber'
const label = 'flex flex-col gap-1 text-[13px] font-bold'
const errText = (e: unknown) => e instanceof Error ? e.message : String(e)

export function CompaniesPage() {
  const m = t.platform
  const [d, setD] = useState<{ companies: Company[]; viewing: string } | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const [creating, setCreating] = useState(false)
  const [adminFor, setAdminFor] = useState<{ id: string; name: string } | null>(null)
  const [reset, setReset] = useState<{ company: Company; admin: Admin } | null>(null)
  const [v, setV] = useState({ company: '', mode: 'live', name: '', username: '' })
  const [password, setPassword] = useState<NewPassword | null>(null)
  const set = (k: keyof typeof v) => (e: { target: { value: string } }) => setV({ ...v, [k]: e.target.value })

  const load = useCallback(() => {
    api<{ companies: Company[]; viewing: string }>('/api/companies').then(x => { setD(x); setErr(null) }).catch(e => setErr(errText(e)))
  }, [])
  useEffect(load, [load])

  async function admin(cid: string, body: { username: string; name?: string }) {
    const a = await api<Answer>(`/api/companies/${encodeURIComponent(cid)}/admin`, body)
    setAdminFor(null)
    setReset(null)
    setPassword({ name: a.user.name, username: a.user.username, password: a.temporary_password })
    load()
  }
  async function view(c: Company) {
    try { await api(`/api/companies/${encodeURIComponent(c.id)}/view`, {}); location.reload() }     // everything on screen is another company's
    catch (e) { toast.error(errText(e)) }
  }

  return (
    <div className="flex min-h-0 flex-1 flex-col gap-4 overflow-y-auto pb-2">
      <div className="flex flex-wrap items-center gap-3">
        <h1 className="text-[22px] font-extrabold">{m.onServer}</h1>
        <Btn tone="primary" onClick={() => { setV({ company: '', mode: 'live', name: '', username: '' }); setCreating(true) }}><Plus className="size-4" />{m.newCompany}</Btn>
      </div>
      {err && <p role="alert" className="text-[13px] font-semibold text-act-text">{m.cantLoad(err)}</p>}
      {!d ? !err && <p className="text-[13px] text-muted-ink">{t.common.loading}</p> : (
        <Panel aria-label={m.onServer} className="rounded-[18px] bg-[var(--fm-solid)] px-5 py-2">
          <ul>
            {d.companies.map(c => (
              <li key={c.id} className="flex flex-wrap items-start gap-x-4 gap-y-2 border-b border-line py-3 last:border-0">
                <div className="min-w-[180px] flex-1">
                  <div className="flex flex-wrap items-center gap-2 text-[15px] font-bold break-words">{c.name}
                    {c.mode === 'simulation' && <Badge>{m.sampleFleet}</Badge>}
                    {c.status !== 'active' && <Badge tone="act">{m.notActive}</Badge>}
                    {c.id === d.viewing && <Badge tone="amber">{m.viewing}</Badge>}
                  </div>
                  <div className="text-[13px] text-muted-ink">{m.users(c.users)}</div>
                </div>
                <ul className="flex min-w-[240px] flex-1 flex-col gap-1.5 text-[13px]">
                  {c.admins.filter(a => a.status === 'active').map(a => (
                    <li key={a.username} className="flex flex-wrap items-center justify-between gap-2">
                      <span className="min-w-0 break-words"><b>{a.name}</b> <span className="text-muted-ink">{m.adminOf(a.username)}</span></span>
                      {c.status === 'active' && <Btn className="px-3 text-[13px]" onClick={() => setReset({ company: c, admin: a })}
                        aria-label={m.resetOf(a.name)}>{m.resetPassword}</Btn>}
                    </li>
                  ))}
                  {c.users === 0 && c.status === 'active' && <li><Btn tone="primary" className="px-3 text-[13px]"
                    onClick={() => { setV({ ...v, name: '', username: '' }); setAdminFor(c) }}>{m.firstAdmin}</Btn></li>}
                </ul>
                {c.status === 'active' && c.id !== d.viewing && <Btn className="px-3 text-[13px]" onClick={() => view(c)} aria-label={m.viewOf(c.name)}>{m.view}</Btn>}
                {c.id !== 'default' && c.id !== d.viewing && <CompanyClosing company={c} onChanged={load} />}
              </li>
            ))}
          </ul>
        </Panel>
      )}
      <StatusPage />
      <AiCosts />
      {d && <AuditLog companies={d.companies} />}

      {creating && (
        <FormDialog title={m.newCompany} help={m.newHelp} submit={m.create} onClose={() => setCreating(false)}
          onSubmit={async () => {
            const r = await api<{ company: Company }>('/api/companies', { name: v.company, mode: v.mode })
            setCreating(false)
            setAdminFor(r.company)
            load()
          }}>
          <label className={label}>{m.companyName}<input className={field} value={v.company} onChange={set('company')} minLength={2} maxLength={120} required autoFocus /></label>
          <label className={label}>{m.fleet}
            <select className={field} value={v.mode} onChange={set('mode')}>
              <option value="live">{m.ownVehicles}</option>
              <option value="simulation">{m.trySample}</option>
            </select>
          </label>
        </FormDialog>
      )}
      {adminFor && (
        <FormDialog title={m.firstAdminOf(adminFor.name)} submit={m.createAdmin} onClose={() => setAdminFor(null)}
          help={m.firstAdminHelp}
          onSubmit={() => admin(adminFor.id, { username: v.username, name: v.name })}>
          <label className={label}>{m.name}<input className={field} value={v.name} onChange={set('name')} maxLength={120} required autoFocus /></label>
          <label className={label}>{m.username}
            <input className={field} value={v.username} onChange={set('username')} minLength={3} maxLength={64} required autoComplete="off" autoCapitalize="none" spellCheck={false} />
            <span className="text-[12px] font-normal text-muted-ink">{m.usernameHelp}</span>
          </label>
        </FormDialog>
      )}
      {reset && <ConfirmDialog title={m.askReset(reset.admin.name)} confirm={m.resetPassword} onClose={() => setReset(null)}
        help={m.resetHelp(reset.company.name)}
        onConfirm={() => admin(reset.company.id, { username: reset.admin.username })} />}
      {password && <TemporaryPasswordDialog {...password} onClose={() => setPassword(null)} />}
    </div>
  )
}
