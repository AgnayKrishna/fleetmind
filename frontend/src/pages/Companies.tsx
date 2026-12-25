// Companies on this server (super admin only): create one, make its first admin, reset an admin who is locked out, and
// choose which one to look at. Everything else inside a company is read only for FleetMind staff.
import { useCallback, useEffect, useState } from 'react'
import { Plus } from 'lucide-react'
import { toast } from 'sonner'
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
        <h1 className="text-[22px] font-extrabold">Companies on this server</h1>
        <Btn tone="primary" onClick={() => { setV({ company: '', mode: 'live', name: '', username: '' }); setCreating(true) }}><Plus className="size-4" />New company</Btn>
      </div>
      {err && <p role="alert" className="text-[13px] font-semibold text-act-text">Couldn't load the companies: {err}</p>}
      {!d ? !err && <p className="text-[13px] text-muted-ink">Loading…</p> : (
        <Panel aria-label="Companies on this server" className="rounded-[18px] bg-[var(--fm-solid)] px-5 py-2">
          <ul>
            {d.companies.map(c => (
              <li key={c.id} className="flex flex-wrap items-start gap-x-4 gap-y-2 border-b border-line py-3 last:border-0">
                <div className="min-w-[180px] flex-1">
                  <div className="flex flex-wrap items-center gap-2 text-[15px] font-bold break-words">{c.name}
                    {c.mode === 'simulation' && <Badge>Sample fleet</Badge>}
                    {c.status !== 'active' && <Badge tone="act">Not active</Badge>}
                    {c.id === d.viewing && <Badge tone="amber">You are viewing this one</Badge>}
                  </div>
                  <div className="text-[13px] text-muted-ink">{c.users === 1 ? '1 user' : `${c.users} users`}</div>
                </div>
                <ul className="flex min-w-[240px] flex-1 flex-col gap-1.5 text-[13px]">
                  {c.admins.filter(a => a.status === 'active').map(a => (
                    <li key={a.username} className="flex flex-wrap items-center justify-between gap-2">
                      <span className="break-all"><b>{a.name}</b> <span className="text-muted-ink">{a.username}, company admin</span></span>
                      {c.status === 'active' && <Btn className="px-3 text-[13px]" onClick={() => setReset({ company: c, admin: a })}
                        aria-label={`Reset the password of ${a.name}`}>Reset password</Btn>}
                    </li>
                  ))}
                  {c.users === 0 && c.status === 'active' && <li><Btn tone="primary" className="px-3 text-[13px]"
                    onClick={() => { setV({ ...v, name: '', username: '' }); setAdminFor(c) }}>Create the first admin</Btn></li>}
                </ul>
                {c.status === 'active' && c.id !== d.viewing && <Btn className="px-3 text-[13px]" onClick={() => view(c)} aria-label={`View ${c.name}`}>View</Btn>}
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
        <FormDialog title="New company" help="It starts with no users. Next you create its first admin." submit="Create company" onClose={() => setCreating(false)}
          onSubmit={async () => {
            const r = await api<{ company: Company }>('/api/companies', { name: v.company, mode: v.mode })
            setCreating(false)
            setAdminFor(r.company)
            load()
          }}>
          <label className={label}>Company name<input className={field} value={v.company} onChange={set('company')} minLength={2} maxLength={120} required autoFocus /></label>
          <label className={label}>Fleet
            <select className={field} value={v.mode} onChange={set('mode')}>
              <option value="live">Its own vehicles (starts empty)</option>
              <option value="simulation">Sample fleet, to try things out</option>
            </select>
          </label>
        </FormDialog>
      )}
      {adminFor && (
        <FormDialog title={`First admin of ${adminFor.name}`} submit="Create admin" onClose={() => setAdminFor(null)}
          help="This person adds everyone else. You get a temporary password to give them."
          onSubmit={() => admin(adminFor.id, { username: v.username, name: v.name })}>
          <label className={label}>Name<input className={field} value={v.name} onChange={set('name')} maxLength={120} required autoFocus /></label>
          <label className={label}>Username
            <input className={field} value={v.username} onChange={set('username')} minLength={3} maxLength={64} required autoComplete="off" autoCapitalize="none" spellCheck={false} />
            <span className="text-[12px] font-normal text-muted-ink">Letters a-z, numbers, dot, dash, or their e-mail address.</span>
          </label>
        </FormDialog>
      )}
      {reset && <ConfirmDialog title={`Reset the password of ${reset.admin.name}?`} confirm="Reset password" onClose={() => setReset(null)}
        help={`Only for an admin of ${reset.company.name} who is locked out. Their old password stops working and they are signed out everywhere.`}
        onConfirm={() => admin(reset.company.id, { username: reset.admin.username })} />}
      {password && <TemporaryPasswordDialog {...password} onClose={() => setPassword(null)} />}
    </div>
  )
}
