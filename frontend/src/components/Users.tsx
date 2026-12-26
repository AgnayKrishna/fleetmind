// Users of the company (Settings page, company admin only): who can sign in, add, edit, disable and reset. The temporary
// password comes back once from the server and is shown once. GET/POST /api/users...; the server checks everything again.
import { useCallback, useEffect, useState } from 'react'
import { Plus } from 'lucide-react'
import { toast } from 'sonner'
import { pick, t } from '@/i18n'
import { api } from '@/lib/api'
import type { FleetState } from '@/lib/types'
import { cn } from '@/lib/utils'
import { ConfirmDialog, FormDialog, TelegramCodeDialog, TemporaryPasswordDialog, type NewPassword, type TelegramCode } from './Dialogs'
import { Badge, Btn } from './fm'
import { TruckPicker } from './TruckPicker'

interface UserRow {
  username: string; name: string; role: string; vehicle_id: string | null; trucks: string[] | null
  status: 'active' | 'disabled'; temporary: boolean
}
type Answer = { user: UserRow; temporary_password?: string }

const ROLES = ['employee', 'driver', 'logistics_admin'] as const
const roleLabel = (r: string) => pick(t.common.role, r) ?? r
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
  const m = t.settings.user
  const had = user?.role === 'employee' ? user.trucks ?? [] : []
  const [trucks, setTrucks] = useState(() => had.filter(id => state.vehicles.some(x => x.id === id)))
  const set = (k: keyof typeof v) => (e: { target: { value: string } }) => setV({ ...v, [k]: e.target.value })
  const ids = state.vehicles.map(x => x.id).sort()
  const leaves = user && user.role !== v.role ? { employee: m.trucksCleared, driver: m.vehicleCleared }[user.role] : null
  return (
    <FormDialog title={user ? m.editOf(user.name) : m.add} onClose={onClose} submit={user ? t.common.save : m.addNow}
      help={user ? m.signsInAs(user.username) : m.addHelp}
      onSubmit={async () => {
        const body = { name: v.name, role: v.role, vehicle_id: v.role === 'driver' ? v.vehicle_id : null }
        const a = await api<Answer>(user ? `/api/users/${encodeURIComponent(user.username)}` : '/api/users', user ? body : { ...body, username: v.username })
        if (v.role === 'employee' && [...trucks].sort().join() !== [...had].sort().join()) {
          try { await api(`/api/users/${encodeURIComponent(a.user.username)}/trucks`, { vehicle_ids: trucks }) }
          catch (e) {           // a new account is there already, and its password must still be shown
            if (user) throw e
            toast.error(m.trucksNotSaved(errText(e)))
          }
        }
        onSaved(a)
      }}>
      <label className={label}>{m.name}
        <input className={field} value={v.name} onChange={set('name')} maxLength={120} required autoFocus /></label>
      {!user && (
        <label className={label}>{m.username}
          <input className={field} value={v.username} onChange={set('username')} maxLength={64} minLength={3} required
            autoComplete="off" autoCapitalize="none" spellCheck={false} />
          <span className="text-[12px] font-normal text-muted-ink">{m.usernameHelp}</span>
        </label>
      )}
      <label className={label}>{m.role}
        <select className={field} value={v.role} onChange={set('role')} disabled={user?.username === me}>
          {ROLES.map(k => <option key={k} value={k}>{t.common.role[k]}</option>)}
        </select>
        <span className="text-[12px] font-normal text-muted-ink">
          {user?.username === me ? m.ownRole : pick(m.roleHelp, v.role)} {leaves}</span>
      </label>
      {v.role === 'driver' && (
        <label className={label}>{m.vehicle}
          <select className={field} value={v.vehicle_id} onChange={set('vehicle_id')} required>
            <option value="" disabled>{m.chooseVehicle}</option>
            {v.vehicle_id && !ids.includes(v.vehicle_id) && <option value={v.vehicle_id}>{m.notInFleet(v.vehicle_id)}</option>}
            {ids.map(id => <option key={id} value={id}>{id}</option>)}
          </select>
          <span className="text-[12px] font-normal text-muted-ink">
            {!ids.length ? m.addVehicles
              : user ? m.newCode : m.share}</span>
        </label>
      )}
      {v.role === 'employee' && <TruckPicker vehicles={state.vehicles} value={trucks} onChange={setTrucks} />}
    </FormDialog>
  )
}

export function Users({ state, me }: { state: FleetState; me: string }) {
  const m = t.settings.user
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
      <Btn tone="primary" className="self-start" onClick={() => setEdit('new')}><Plus className="size-4" />{m.add}</Btn>
      {err && <p role="alert" className="text-[13px] font-semibold text-act-text">{m.cantLoad(err)}</p>}
      {!users ? !err && <p className="text-[13px] text-muted-ink">{t.common.loading}</p> : (
        <ul>
          {users.map(u => (
            <li key={u.username} className="flex flex-wrap items-center gap-x-4 gap-y-2 border-t border-line py-3">
              <div className={cn('min-w-[180px] flex-1', u.status === 'disabled' && 'opacity-60')}>
                <div className="flex flex-wrap items-center gap-2 text-[14px] font-bold break-words">{u.name}
                  {u.username === me && <Badge tone="amber">{t.common.you}</Badge>}
                  {u.status === 'disabled' ? <Badge tone="act">{m.disabled}</Badge> : u.temporary && <Badge tone="watch">{m.temporary}</Badge>}
                  {tg?.linked.includes(u.username) && <Badge>Telegram</Badge>}
                </div>
                <div className="text-[13px] break-all text-muted-ink">{u.username}</div>
              </div>
              <div className="min-w-[150px] text-[13px]">
                <b>{roleLabel(u.role)}</b>
                <span className="text-muted-ink">{u.role === 'driver' ? ` · ${u.vehicle_id ?? m.noVehicle}` : u.trucks ? ` · ${m.trucks(u.trucks.length)}` : ''}</span>
                {u.trucks?.length === 0 && u.status === 'active' && <span className="block text-watch-text">{m.assignHintShort}</span>}
              </div>
              <div className="flex flex-wrap gap-2">
                <Btn className="px-3 text-[13px]" onClick={() => setEdit(u)} aria-label={m.editOf(u.name)}>{t.common.edit}</Btn>
                {tg?.linked.includes(u.username) ? (
                  <Btn className="px-3 text-[13px]" onClick={() => setAsk({ what: 'telegram', user: u })} aria-label={m.disconnectOf(u.name)}>{m.disconnectTelegram}</Btn>
                ) : tg?.enabled && tg.company_on && u.status === 'active' && ['driver', 'logistics_admin'].includes(u.role) && (
                  <Btn className="px-3 text-[13px]" aria-label={m.codeFor(u.name)}
                    onClick={() => api<Omit<TelegramCode, 'name'>>('/api/telegram/link-code', { username: u.username })
                      .then(c => setCode({ name: u.name, code: c.code, valid_min: c.valid_min, link: c.link })).catch(e => toast.error(errText(e)))}>{m.code}</Btn>
                )}
                {u.username !== me && (u.status === 'active' ? <>
                  <Btn className="px-3 text-[13px]" onClick={() => setAsk({ what: 'reset', user: u })} aria-label={m.resetOf(u.name)}>{m.reset}</Btn>
                  <Btn tone="danger" className="px-3 text-[13px]" onClick={() => setAsk({ what: 'disable', user: u })} aria-label={m.disableOf(u.name)}>{m.disable}</Btn>
                </> : (
                  <Btn className="px-3 text-[13px]" aria-label={m.enableOf(u.name)}
                    onClick={() => act(u, 'enable').then(a => saved(a, m.enabled(u.name))).catch(e => toast.error(errText(e)))}>{m.enable}</Btn>
                ))}
              </div>
            </li>
          ))}
        </ul>
      )}
      {edit && <UserDialog user={edit === 'new' ? null : edit} me={me} state={state} onClose={() => setEdit(null)} onSaved={a => saved(a, m.saved)} />}
      {ask?.what === 'disable' && <ConfirmDialog title={m.askDisable(ask.user.name)} confirm={m.disable} danger onClose={() => setAsk(null)}
        help={m.disableHelp}
        onConfirm={async () => saved(await act(ask.user, 'disable'), m.isDisabled(ask.user.name))} />}
      {ask?.what === 'reset' && <ConfirmDialog title={m.askReset(ask.user.name)} confirm={m.reset} onClose={() => setAsk(null)}
        help={m.resetHelp}
        onConfirm={async () => saved(await act(ask.user, 'reset-password'), '')} />}
      {ask?.what === 'telegram' && <ConfirmDialog title={m.askDisconnect(ask.user.name)} confirm={m.disconnect} onClose={() => setAsk(null)}
        help={m.disconnectHelp}
        onConfirm={async () => {
          await api('/api/telegram/disconnect', { username: ask.user.username })
          setAsk(null)
          toast.success(m.disconnected(ask.user.name))
          load()
        }} />}
      {code && <TelegramCodeDialog {...code} onClose={() => { setCode(null); load() }} />}
      {password && <TemporaryPasswordDialog {...password} onClose={() => setPassword(null)} />}
    </>
  )
}
