// Change your own password: after signing in with a temporary password (forced) or from the account menu. Used by the
// dashboard (English) and the driver page (its own language). The server checks everything again.
import { useState } from 'react'
import { ApiError, changePassword } from '@/lib/api'
import type { User } from '@/lib/types'
import { Btn, Logo, Panel } from './fm'

export const PASSWORD_TEXT = {
  title: 'Change password', forcedTitle: 'Choose your own password',
  forcedHelp: 'You signed in with a temporary password. Choose your own to continue.',
  help: 'You stay signed in here. Every other device is logged out.',
  current: 'Current password', temporary: 'Temporary password', next: 'New password', repeat: 'New password again',
  rules: 'At least 10 characters', save: 'Save password', cancel: 'Cancel', signOut: 'Sign out', done: 'Password changed',
  short: 'Use at least 10 characters.', same: 'Choose a password that is different from the old one.',
  username: 'The password can’t be your username.', mismatch: 'The two new passwords are not the same.',
  wrong: 'The current password is wrong.', tooMany: 'Too many wrong tries. Wait 5 minutes and try again.',
  offline: 'No connection. The password was not changed. Try again.',
}
export type PasswordText = typeof PASSWORD_TEXT

const input = 'min-h-12 w-full rounded-[14px] border border-line bg-chip px-3 text-[16px] font-medium text-ink outline-none focus-visible:border-amber'

export function PasswordForm({ user, text: t = PASSWORD_TEXT, onDone, onCancel }: {
  user: User
  text?: PasswordText
  onDone: (u: User) => void
  onCancel: () => void
}) {
  const forced = !!user.must_change_password
  const [v, setV] = useState({ current: '', next: '', repeat: '' })
  const [err, setErr] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  async function submit() {
    const bad = v.next.length < 10 ? t.short : v.next === v.current ? t.same
      : v.next.trim().toLowerCase() === user.username ? t.username : v.next !== v.repeat ? t.mismatch : null
    setErr(bad)
    if (bad) return
    setBusy(true)
    try { onDone(await changePassword(v.current, v.next)) }
    catch (e) {
      setErr(!(e instanceof ApiError) ? t.offline : e.status === 403 ? t.wrong : e.status === 429 ? t.tooMany : e.message)
      setBusy(false)
    }
  }
  const row = (key: keyof typeof v, label: string, autoComplete: string, hint?: string) => (
    <label className="flex flex-col gap-1 text-[13px] font-semibold text-muted-ink">{label}
      <input type="password" value={v[key]} onChange={e => setV({ ...v, [key]: e.target.value })} autoComplete={autoComplete}
        maxLength={200} required className={input} />
      {hint && <span className="text-[12px] font-normal">{hint}</span>}
    </label>
  )
  return (
    <form className="flex flex-col gap-3" onSubmit={e => { e.preventDefault(); submit() }}>
      <input type="text" value={user.username} readOnly hidden autoComplete="username" />
      {row('current', forced ? t.temporary : t.current, 'current-password')}
      {row('next', t.next, 'new-password', t.rules)}
      {row('repeat', t.repeat, 'new-password')}
      {err && <p role="alert" className="text-[13px] font-semibold text-act-text">{err}</p>}
      <div className="flex gap-2.5">
        <Btn type="button" size="lg" disabled={busy} onClick={onCancel}>{forced ? t.signOut : t.cancel}</Btn>
        <Btn tone="primary" size="lg" type="submit" className="flex-1" disabled={busy}>{t.save}</Btn>
      </div>
    </form>
  )
}

/** The whole screen, right after signing in with a temporary password. Nothing else works until it is changed. */
export function ForcedPasswordChange({ user, onDone, onSignOut }: { user: User; onDone: (u: User) => void; onSignOut: () => void }) {
  return (
    <main className="fixed inset-0 grid place-items-center overflow-auto bg-background p-4">
      <Panel className="w-full max-w-[440px] p-6" aria-labelledby="pw-title">
        <div className="mb-5 flex items-center gap-3">
          <Logo size={36} />
          <div>
            <h1 id="pw-title" className="text-[20px] font-extrabold tracking-[-0.3px]">{PASSWORD_TEXT.forcedTitle}</h1>
            <p className="text-[13px] text-muted-ink">{PASSWORD_TEXT.forcedHelp}</p>
          </div>
        </div>
        <PasswordForm user={user} onDone={onDone} onCancel={onSignOut} />
      </Panel>
    </main>
  )
}
