// The audit log: who did what, newest first, with filters and a CSV download. GET /api/audit, /api/audit.csv.
// The company admin sees their own company (Settings). FleetMind staff pick a company, or see what staff did (Companies
// page); the server hides amounts from them. No route changes an entry; backend/retention.py deletes old ones.
import { useEffect, useRef, useState } from 'react'
import { Download } from 'lucide-react'
import { lang, LOCALE, pick, t, tr } from '@/i18n'
import { API, api, authHeaders } from '@/lib/api'
import { Badge, Btn, Panel } from '@/components/fm'

interface Entry { id: number; at: number; username: string | null; role: string; action: string; target: string; details: string; ip: string | null }
interface Answer { entries: Entry[]; next: number | null; people: { username: string; name: string }[]; kinds: string[] }

const field = 'min-h-10 w-full rounded-[12px] border border-line bg-chip px-3 text-[14px] text-ink outline-none focus-visible:border-amber'
const label = 'flex min-w-0 flex-1 basis-[150px] flex-col gap-1 text-[13px] font-bold'
const cell = 'border-t border-line px-2 py-2 align-top'
const errText = (e: unknown) => e instanceof Error ? e.message : String(e)
const nothing = { person: '', kind: '', start: '', end: '' }

/** The name a setting has on the Settings page. */
function settingName(key: string): string {
  const s = t.settings
  return pick(t.common.rates, key) ?? pick<string>({
    company_name: s.companyName, company_address: s.address, company_reg_no: s.regNo, company_vat_no: s.vatNo, approval_limit_eur: s.limit,
    ask_first: s.askFirst, ai_daily_cap_usd: s.daily, telegram_on: s.telegramFor, telegram_summary_at: s.summaryAt, location_days: s.tracker.keep,
  }, key) ?? key
}
/** A username, or what stands there once a driver is deleted ("deleted driver", "a driver"): a username has no space. */
const personOf = (username: string) => username.includes(' ') ? tr(username) : username
const isSetting = (e: Entry) => e.action === 'settings.change' || e.action === 'money.rates'

/** What the server wrote about an entry (backend/audit.py), in the language on the screen. */
function detailsOf(e: Entry): string {
  let x = e.details
  if (e.target === 'ask_first') x = x.replace(/\w+/g, k => pick(t.common.kind, k) ?? k)
  if (e.action === 'export.audit') x = x.replace(/(?<=\bkind: )\w+/, k => pick(t.logs.audit.kinds, k) ?? k)
  if (e.action === 'order.assign') return x.replace(/^to /, '')
  // "old -> new", "question -> answer": each side is a text of its own
  return isSetting(e) || /^(user|approval)\./.test(e.action) ? x.split(' -> ').map(s => tr(s)).join(' -> ') : tr(x)
}

/** companies: only for FleetMind staff, who choose one of them. */
export function AuditLog({ companies }: { companies?: { id: string; name: string }[] }) {
  const m = t.logs.audit
  const [company, setCompany] = useState('')
  const [f, setF] = useState(nothing)
  const [d, setD] = useState<Answer | null>(null)
  const [busy, setBusy] = useState<'list' | 'csv' | null>('list')
  const [err, setErr] = useState<string | null>(null)
  const asked = useRef(0)                       // an older answer must not replace the filters chosen last

  const query = new URLSearchParams(Object.entries({ company, ...f }).filter(([, v]) => v)).toString()

  async function read(before?: number) {
    const n = ++asked.current
    setBusy('list'); setErr(null)
    try {
      const x = await api<Answer>(`/api/audit?${query}${before ? `&before=${before}` : ''}`)
      if (n === asked.current) setD(old => before && old ? { ...x, entries: [...old.entries, ...x.entries] } : x)
    } catch (e) {
      if (n === asked.current) { setErr(t.logs.audit.cantLoad(errText(e))); if (!before) setD(old => old && { ...old, entries: [], next: null }) }
    } finally { if (n === asked.current) setBusy(null) }
  }
  // eslint-disable-next-line react-hooks/exhaustive-deps
  useEffect(() => { void read(); return () => { asked.current++ } }, [query])

  async function csv() {
    setBusy('csv'); setErr(null)
    try {
      const res = await fetch(`${API}/api/audit.csv?${query}`, { headers: authHeaders() })
      if (!res.ok) throw new Error(t.common.error(res.status))
      const a = document.createElement('a')
      a.href = URL.createObjectURL(await res.blob())
      a.download = 'fleetmind-audit-log.csv'
      a.click()
      setTimeout(() => URL.revokeObjectURL(a.href), 1000)
    } catch (e) { setErr(t.logs.audit.cantDownload(errText(e))) }
    finally { setBusy(b => b === 'csv' ? null : b) }
  }

  const set = (k: keyof typeof f) => (e: { target: { value: string } }) => setF({ ...f, [k]: e.target.value })
  const names = Object.fromEntries((d?.people ?? []).map(p => [p.username, p.name]))
  const who = (e: Entry) => e.role === 'ai' ? m.ai : e.role === 'superadmin' ? m.support : e.username ? names[e.username] ?? personOf(e.username) : m.unknown
  const when = new Intl.DateTimeFormat(LOCALE[lang], { timeZone: 'Europe/Riga', day: '2-digit', month: '2-digit', year: 'numeric', hour: '2-digit', minute: '2-digit', second: '2-digit' })
  return (
    <Panel aria-label={m.title} className="flex flex-col gap-4 rounded-[18px] bg-[var(--fm-solid)] p-5 lg:col-span-2">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="text-[18px] font-extrabold">{m.title}</h2>
          <p className="mt-0.5 text-[13px] text-muted-ink">{companies ? m.helpStaff : m.help}</p>
        </div>
        <Btn onClick={csv} disabled={busy !== null || !d?.entries.length}><Download className="size-4" />{busy === 'csv' ? m.preparing : m.csv}</Btn>
      </div>
      <div className="flex flex-wrap gap-3">
        {companies && (
          <label className={label}>{m.company}
            <select className={field} value={company} onChange={e => { setCompany(e.target.value); setF({ ...f, person: '' }) }}>
              <option value="">{m.staffOnly}</option>
              {companies.map(c => <option key={c.id} value={c.id}>{c.name}</option>)}
            </select>
          </label>
        )}
        <label className={label}>{m.person}
          <select className={field} value={f.person} onChange={set('person')}>
            <option value="">{m.everyone}</option>
            {d?.people.map(p => <option key={p.username} value={p.username}>{p.name} ({p.username})</option>)}
            {(!companies || company) && <><option value="@ai">{m.ai}</option><option value="@staff">{m.support}</option></>}
          </select>
        </label>
        <label className={label}>{m.kind}
          <select className={field} value={f.kind} onChange={set('kind')}>
            <option value="">{m.allKinds}</option>
            {d?.kinds.map(k => <option key={k} value={k}>{pick(m.kinds, k) ?? k}</option>)}
          </select>
        </label>
        <label className={label}>{m.from}<input type="date" className={field} value={f.start} max={f.end || undefined} onChange={set('start')} /></label>
        <label className={label}>{m.to}<input type="date" className={field} value={f.end} min={f.start || undefined} onChange={set('end')} /></label>
      </div>
      {err && <p role="alert" className="text-[13px] font-semibold text-act-text">{err}</p>}
      {!d ? !err && <p className="text-[13px] text-muted-ink">{t.common.loading}</p> : !d.entries.length ? !err && <p className="text-[13px] text-muted-ink">{busy === 'list' ? t.common.loading : m.empty}</p> : (
        <div className="scroll-thin max-h-[480px] overflow-auto" tabIndex={0} role="region" aria-label={m.title} aria-busy={busy === 'list'}>
          <table className="w-full min-w-[640px] text-[13px]">
            <thead><tr>{[m.time, m.who, m.what, m.target, m.details].map(h => (
              <th key={h} scope="col" className="px-2 py-2 text-left text-[12px] font-bold whitespace-nowrap text-muted-ink">{h}</th>))}</tr></thead>
            <tbody>
              {d.entries.map(e => (
                <tr key={e.id}>
                  <td className={`${cell} num whitespace-nowrap`}>{when.format(e.at * 1000)}</td>
                  <td className={cell}><b className="break-words">{who(e)}</b>{e.username && <div className="break-all text-muted-ink">{personOf(e.username)}</div>}</td>
                  <td className={cell}>{e.action === 'login.failed' ? <Badge tone="watch">{m.actions[e.action]}</Badge> : pick(m.actions, e.action) ?? e.action}</td>
                  <td className={`${cell} [overflow-wrap:anywhere]`}>{isSetting(e) ? settingName(e.target) : e.action.startsWith('user.') ? personOf(e.target) : e.target}</td>
                  <td className={`${cell} [overflow-wrap:anywhere]`}>{detailsOf(e)}{e.ip && <div className="text-muted-ink">{m.address(e.ip)}</div>}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {d?.next && <Btn className="self-center" disabled={busy !== null} onClick={() => read(d.next!)}>{busy === 'list' ? t.common.loading : m.more}</Btn>}
    </Panel>
  )
}
