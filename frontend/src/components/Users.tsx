// Users of the company (Settings page, company admin only): who can sign in, add, edit, disable and reset. The temporary
// password comes back once from the server and is shown once. GET/POST /api/users...; the server checks everything again.
import { useCallback, useEffect, useState } from 'react'
import { Plus } from 'lucide-react'
import { toast } from 'sonner'
import { api } from '@/lib/api'
import type { FleetState } from '@/lib/types'
import { cn } from '@/lib/utils'
import { ConfirmDialog, FormDialog, TelegramCodeDialog, TemporaryPasswordDialog, type NewPassword, type TelegramCode } from './Dialogs'
import { Badge, Btn } from './fm'

interface UserRow {
  username: string; name: string; role: string; vehicle_id: string | null; trucks: string[] | null
  status: 'active' | 'disabled'; temporary: boolean
}
type Answer = { user: UserRow; temporary_password?: string }

const ROLES: [string, string, string][] = [
  ['employee', 'Dispatcher', 'Approves up to the approval limit, creates and assigns orders, messages drivers. No prices or settings.'],
  ['driver', 'Driver', 'Only the phone page of their own vehicle.'],
  ['logistics_admin', 'Company admin', 'Everything in the company: approvals of any size, prices, settings and users.'],
]
const roleLabel = (r: string) => ROLES.find(x => x[0] === r)?.[1] ?? r
const field = 'min-h-11 w-full rounded-[12px] border border-line bg-chip px-3 text-[16px] text-ink outline-none focus-visible:border-amber disabled:opacity-60'
const label = 'flex flex-col gap-1 text-[13px] font-bold'
const errText = (e: unknown) => e instanceof Error ? e.message : String(e)

function UserDialog({ user, me, state, onClose, onSaved }: {
  user: UserRow | null          // null = a new one
  me: string
  state: FleetState
  onClose: () => void
  onSaved: (a: Answer) => void
}) {
  const [v, setV] = useState({ name: user?.name ?? '', username: '', role: user?.role ?? 'employee', vehicle_id: user?.vehicle_id ?? '' })
  const set = (k: keyof typeof v) => (e: { target: { value: string } }) => setV({ ...v, [k]: e.target.value })
  const ids = state.vehicles.map(x => x.id).sort()
  const leaves = user && user.role !== v.role ? { employee: 'Their assigned trucks are cleared.', driver: 'Their vehicle is cleared.' }[user.role] : null
  return (
    <FormDialog title={user ? `Edit ${user.name}` : 'Add a user'} onClose={onClose} submit={user ? 'Save' : 'Add user'}
      help={user ? `Signs in as ${user.username}` : 'You get a temporary password to give them. They choose their own when they first sign in.'}
      onSubmit={async () => {
        const body = { name: v.name, role: v.role, vehicle_id: v.role === 'driver' ? v.vehicle_id : null }
        onSaved(await api<Answer>(user ? `/api/users/${encodeURIComponent(user.username)}` : '/api/users', user ? body : { ...body, username: v.username }))
      }}>
      <label className={label}>Name
        <input className={field} value={v.name} onChange={set('name')} maxLength={120} required autoFocus /></label>
      {!user && (
        <label className={label}>Username
          <input className={field} value={v.username} onChange={set('username')} maxLength={64} minLength={3} required
            autoComplete="off" autoCapitalize="none" spellCheck={false} />
          <span className="text-[12px] font-normal text-muted-ink">What they sign in with. Letters a-z, numbers, dot, dash, or their e-mail address.</span>
        </label>
      )}
      <label className={label}>Role
        <select className={field} value={v.role} onChange={set('role')} disabled={user?.username === me}>
          {ROLES.map(([k, l]) => <option key={k} value={k}>{l}</option>)}
        </select>
        <span className="text-[12px] font-normal text-muted-ink">
          {user?.username === me ? 'You can’t change your own role. Ask another admin.' : ROLES.find(r => r[0] === v.role)?.[2]} {leaves}</span>
      </label>
      {v.role === 'driver' && (
        <label className={label}>Vehicle
          <select className={field} value={v.vehicle_id} onChange={set('vehicle_id')} required>
            <option value="" disabled>Choose a vehicle</option>
            {v.vehicle_id && !ids.includes(v.vehicle_id) && <option value={v.vehicle_id}>{v.vehicle_id} (not in your fleet)</option>}
            {ids.map(id => <option key={id} value={id}>{id}</option>)}
          </select>
          <span className="text-[12px] font-normal text-muted-ink">
            {!ids.length ? 'Add your vehicles first (Fleet, set up from a file).'
              : user ? 'If they use Telegram, a new vehicle needs a new Telegram code.' : 'Two drivers can share one vehicle.'}</span>
        </label>
      )}
    </FormDialog>
  )
}

export function Users({ state, me }: { state: FleetState; me: string }) {
  const [users, setUsers] = useState<UserRow[] | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const [edit, setEdit] = useState<UserRow | 'new' | null>(null)
  const [ask, setAsk] = useState<{ what: 'disable' | 'reset' | 'telegram'; user: UserRow } | null>(null)
  const [password, setPassword] = useState<NewPassword | null>(null)
  const [tg, setTg] = useState<{ enabled: boolean; linked: string[]; company_on: boolean } | null>(null)
  const [code, setCode] = useState<TelegramCode | null>(null)

  const load = useCallback(() => {
    api<{ enabled: boolean; linked: string[]; company_on: boolean }>('/api/telegram').then(setTg).catch(() => setTg(null))
    api<{ users: UserRow[] }>('/api/users').then(d => { setUsers(d.users); setErr(null) }).catch(e => setErr(errText(e)))
  }, [])
  useEffect(load, [load])

  function saved(a: Answer, done: string) {
    setEdit(null)
    setAsk(null)
    if (a.temporary_password) setPassword({ name: a.user.name, username: a.user.username, password: a.temporary_password })
    else toast.success(done)
    load()
  }
  const act = (u: UserRow, path: string) => api<Answer>(`/api/users/${encodeURIComponent(u.username)}/${path}`, {})

  return (
    <>
      <Btn tone="primary" className="self-start" onClick={() => setEdit('new')}><Plus className="size-4" />Add a user</Btn>
      {err && <p role="alert" className="text-[13px] font-semibold text-act-text">Couldn't load the users: {err}</p>}
      {!users ? !err && <p className="text-[13px] text-muted-ink">Loading…</p> : (
        <ul>
          {users.map(u => (
            <li key={u.username} className="flex flex-wrap items-center gap-x-4 gap-y-2 border-t border-line py-3">
              <div className={cn('min-w-[180px] flex-1', u.status === 'disabled' && 'opacity-60')}>
                <div className="flex flex-wrap items-center gap-2 text-[14px] font-bold break-words">{u.name}
                  {u.username === me && <Badge tone="amber">You</Badge>}
                  {u.status === 'disabled' ? <Badge tone="act">Disabled</Badge> : u.temporary && <Badge tone="watch">Temporary password</Badge>}
                  {tg?.linked.includes(u.username) && <Badge>Telegram</Badge>}
                </div>
                <div className="text-[13px] break-all text-muted-ink">{u.username}</div>
              </div>
              <div className="min-w-[150px] text-[13px]">
                <b>{roleLabel(u.role)}</b>
                <span className="text-muted-ink">{u.role === 'driver' ? ` · ${u.vehicle_id ?? 'no vehicle'}` : u.trucks ? ` · ${u.trucks.length} trucks` : ''}</span>
              </div>
              <div className="flex flex-wrap gap-2">
                <Btn className="px-3 text-[13px]" onClick={() => setEdit(u)} aria-label={`Edit ${u.name}`}>Edit</Btn>
                {tg?.linked.includes(u.username) ? (
                  <Btn className="px-3 text-[13px]" onClick={() => setAsk({ what: 'telegram', user: u })} aria-label={`Disconnect ${u.name} from Telegram`}>Disconnect Telegram</Btn>
                ) : tg?.enabled && tg.company_on && u.status === 'active' && ['driver', 'logistics_admin'].includes(u.role) && (
                  <Btn className="px-3 text-[13px]" aria-label={`Telegram code for ${u.name}`}
                    onClick={() => api<Omit<TelegramCode, 'name'>>('/api/telegram/link-code', { username: u.username })
                      .then(c => setCode({ name: u.name, code: c.code, valid_min: c.valid_min, link: c.link })).catch(e => toast.error(errText(e)))}>Telegram code</Btn>
                )}
                {u.username !== me && (u.status === 'active' ? <>
                  <Btn className="px-3 text-[13px]" onClick={() => setAsk({ what: 'reset', user: u })} aria-label={`Reset the password of ${u.name}`}>Reset password</Btn>
                  <Btn tone="danger" className="px-3 text-[13px]" onClick={() => setAsk({ what: 'disable', user: u })} aria-label={`Disable ${u.name}`}>Disable</Btn>
                </> : (
                  <Btn className="px-3 text-[13px]" aria-label={`Enable ${u.name}`}
                    onClick={() => act(u, 'enable').then(a => saved(a, `${u.name} can sign in again`)).catch(e => toast.error(errText(e)))}>Enable</Btn>
                ))}
              </div>
            </li>
          ))}
        </ul>
      )}
      {edit && <UserDialog user={edit === 'new' ? null : edit} me={me} state={state} onClose={() => setEdit(null)} onSaved={a => saved(a, 'Saved')} />}
      {ask?.what === 'disable' && <ConfirmDialog title={`Disable ${ask.user.name}?`} confirm="Disable" danger onClose={() => setAsk(null)}
        help="They are signed out everywhere at once and can’t sign in. Nothing is deleted, and you can enable them again."
        onConfirm={async () => saved(await act(ask.user, 'disable'), `${ask.user.name} is disabled`)} />}
      {ask?.what === 'reset' && <ConfirmDialog title={`Reset the password of ${ask.user.name}?`} confirm="Reset password" onClose={() => setAsk(null)}
        help="Their old password stops working and they are signed out everywhere. You get a temporary password to give them."
        onConfirm={async () => saved(await act(ask.user, 'reset-password'), '')} />}
      {ask?.what === 'telegram' && <ConfirmDialog title={`Disconnect ${ask.user.name} from Telegram?`} confirm="Disconnect" onClose={() => setAsk(null)}
        help="Their chat stops working at once. They need a new code to connect again."
        onConfirm={async () => {
          await api('/api/telegram/disconnect', { username: ask.user.username })
          setAsk(null)
          toast.success(`${ask.user.name} is disconnected from Telegram`)
          load()
        }} />}
      {code && <TelegramCodeDialog {...code} onClose={() => { setCode(null); load() }} />}
      {password && <TemporaryPasswordDialog {...password} onClose={() => setPassword(null)} />}
    </>
  )
}
