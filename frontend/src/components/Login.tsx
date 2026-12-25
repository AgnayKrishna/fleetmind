import { useEffect, useState } from 'react'
import { Eye } from 'lucide-react'
import { t, useLang } from '@/i18n'
import { API, api, login, loginGuest, setLanguage } from '@/lib/api'
import type { Role, User } from '@/lib/types'
import { Btn, LangSwitch, Logo, Panel } from './fm'

/** password is missing on the public demo (PUBLIC_DEMO) or when it is set on the server: tap fills the username only. */
interface DemoAccount { username: string; password?: string; name: string; role: Role; vehicle_id: string | null }

export function Login({ onSignedIn }: { onSignedIn: (u: User) => void }) {
  const lang = useLang()
  const [username, setUsername] = useState('')
  const [password, setPassword] = useState('')
  const [err, setErr] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [accounts, setAccounts] = useState<DemoAccount[] | null>(null)
  const [guestOk, setGuestOk] = useState(false)

  useEffect(() => {
    api<{ accounts: DemoAccount[]; guest?: boolean }>('/api/auth/demo-accounts')
      .then(d => { setAccounts(d.accounts); setGuestOk(!!d.guest) })
      .catch(() => setErr(t.shell.noBackendAt(API || location.origin)))
  }, [])

  async function run(fn: () => Promise<User>) {
    setBusy(true)
    setErr(null)
    try { onSignedIn(await fn()) }
    catch (e) {    // TypeError: no connection
 setErr(e instanceof Error && !(e instanceof TypeError) ? e.message : t.common.cantReach) }
    finally { setBusy(false) }
  }

  return (
    <div className="fixed inset-0 z-50 grid place-items-center overflow-auto p-4"
      style={{ background: 'color-mix(in srgb, var(--fm-bg) 55%, transparent)' }}>
      <Panel className="w-full max-w-[440px] p-6" role="dialog" aria-modal="true" aria-labelledby="login-title">
        <LangSwitch lang={lang} className="mb-4 justify-end"
          onChange={async l => { setErr(await setLanguage(l, null) === 'ok' ? null : t.shell.languageNotLoaded) }} />
        <div className="flex items-center gap-3">
          <Logo size={36} />
          <div>
            <h1 id="login-title" className="text-[20px] font-extrabold tracking-[-0.3px]">{t.shell.signInTitle}</h1>
            <p className="text-[13px] text-muted-ink">{t.shell.signInHelp}</p>
          </div>
        </div>
        <form className="mt-5 flex flex-col gap-3" onSubmit={e => { e.preventDefault(); run(() => login(username.trim(), password)) }}>
          <label className="flex flex-col gap-1 text-[13px] font-semibold text-muted-ink">{t.shell.username}
            <input value={username} onChange={e => setUsername(e.target.value)} autoComplete="username" required autoFocus
              className="min-h-11 rounded-[14px] border border-line bg-chip px-3 text-[16px] font-medium text-ink outline-none focus-visible:border-amber" />
          </label>
          <label className="flex flex-col gap-1 text-[13px] font-semibold text-muted-ink">{t.shell.password}
            <input type="password" value={password} onChange={e => setPassword(e.target.value)} autoComplete="current-password" required
              className="min-h-11 rounded-[14px] border border-line bg-chip px-3 text-[16px] font-medium text-ink outline-none focus-visible:border-amber" />
          </label>
          {err && <p role="alert" className="text-[13px] font-semibold text-act-text">{err}</p>}
          <Btn tone="primary" size="lg" type="submit" disabled={busy}>{t.shell.signIn}</Btn>
          {guestOk && (
            <Btn type="button" size="lg" disabled={busy} onClick={() => run(loginGuest)}>
              <Eye className="size-4" /> {t.shell.asGuest} <span className="font-medium text-muted-ink">{t.shell.readOnly}</span>
            </Btn>
          )}
        </form>
        {accounts && accounts.length > 0 && (
          <div className="mt-6">
            <h2 className="text-[15px] font-extrabold">{t.shell.demoAccounts}</h2>
            <p className="mb-2 text-[13px] text-muted-ink">{accounts.some(a => a.password)
              ? t.shell.tapToSignIn
              : t.shell.tapToFill}</p>
            <div className="grid grid-cols-2 gap-2">
              {accounts.map(a => (
                <button key={a.username} type="button" disabled={busy}
                  onClick={() => {
                    setUsername(a.username)
                    if (a.password) { const pw = a.password; setPassword(pw); run(() => login(a.username, pw)) }
                    else { setPassword(''); (document.querySelector('input[type=password]') as HTMLInputElement | null)?.focus() }
                  }}
                  className="flex min-h-11 flex-col items-start rounded-[14px] bg-chip px-3 py-2 text-left hover:bg-amber-tint focus-visible:outline-2 focus-visible:outline-amber">
                  <span className="text-[13px] font-bold">{t.common.role[a.role]}</span>
                  <span className="text-[12px] text-muted-ink">{a.name}{a.vehicle_id ? ` · ${a.vehicle_id}` : ''}</span>
                </button>
              ))}
            </div>
          </div>
        )}
      </Panel>
    </div>
  )
}
