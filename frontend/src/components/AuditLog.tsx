// The audit log: who did what, newest first, with filters and a CSV download. GET /api/audit, /api/audit.csv.
// The company admin sees their own company (Settings). FleetMind staff pick a company, or see what staff did (Companies
// page); the server hides amounts from them. No route changes an entry; backend/retention.py deletes old ones.
import { useEffect, useRef, useState } from 'react'
import { Download } from 'lucide-react'
import { API, api, authHeaders } from '@/lib/api'
import { Badge, Btn, Panel } from '@/components/fm'

const TEXT = {
  title: 'Activity log',
  help: 'Who did what in your company. Nobody can edit an entry. Entries are deleted after one year.',
  helpStaff: 'Who did what. Prices and amounts are hidden. Nobody can edit an entry. Entries are deleted after one year.',
  company: 'Company', staffOnly: 'FleetMind staff',
  person: 'Person', everyone: 'Everyone', support: 'FleetMind support', ai: 'AI team', unknown: 'Unknown username',
  kind: 'Kind', allKinds: 'Everything', from: 'From', to: 'To',
  time: 'Time', who: 'Who', what: 'What', target: 'About', details: 'Details',
  address: (ip: string) => `Network address: ${ip}`,
  loading: 'Loading…', empty: 'No entries for this choice.', more: 'Load more',
  csv: 'Download CSV', preparing: 'Preparing…',
  loadError: "Couldn't load the log:", csvError: "Couldn't download the file:", status: (n: number) => `Error ${n}`,
  kinds: {
    login: 'Sign-ins', user: 'Users', company: 'Companies', settings: 'Settings', money: 'Prices and invoices', approval: 'Approvals and undo',
    ai: 'AI actions', order: 'Orders', export: 'Downloads', import: 'Imports', tracker: 'GPS trackers', telegram: 'Telegram',
  } as Record<string, string>,
  actions: {
    'login.ok': 'Signed in', 'login.failed': 'Failed sign-in', 'login.out': 'Signed out', 'login.out_everywhere': 'Signed out on all devices',
    'user.create': 'Added a user', 'user.change': 'Changed a user', 'user.disable': 'Disabled a user', 'user.enable': 'Enabled a user',
    'user.temporary_password': 'Set a temporary password', 'user.own_password': 'Changed their own password', 'user.trucks': 'Changed assigned trucks',
    'user.delete': 'Deleted a driver for good', 'export.company': 'Downloaded all company data', 'export.driver': 'Downloaded a driver\'s data',
    'company.disable': 'Disabled the company', 'company.enable': 'Enabled the company', 'company.delete': 'Deleted a company for good',
    'company.create': 'Created the company', 'company.view': 'Opened the company','settings.change': 'Changed a setting',
    'money.rates': 'Changed a rate', 'money.price': 'Set an order price', 'money.invoice': 'Made an invoice',
    'approval.approved': 'Approved', 'approval.rejected': 'Rejected', 'approval.undo': 'Undid an AI action', 'approval.redo': 'Redid an AI action',
    'ai.assign': 'Assigned an order', 'ai.reroute': 'Rerouted vehicles', 'ai.service_trip': 'Sent a vehicle for service',
    'ai.customer_notice': 'Told customers about a delay', 'ai.action': 'Did something on its own',
    'order.create': 'Created an order', 'order.assign': 'Assigned an order', 'order.loaded': 'Loaded an order', 'order.delivered': 'Delivered an order',
    'order.sample_add': 'Added sample orders', 'order.sample_remove': 'Removed sample orders',
    'export.invoice': 'Opened or downloaded an invoice', 'export.savings': 'Downloaded the savings report', 'export.audit': 'Downloaded this log',
    'import.depots': 'Imported depots', 'import.vehicles': 'Imported vehicles', 'import.drivers': 'Imported drivers',
    'import.fuel': 'Imported fuel cards', 'import.mileage': 'Imported mileage', 'import.undo': 'Undid an import',
    'tracker.connect': 'Connected a tracker account', 'tracker.match': 'Matched vehicles with trackers', 'tracker.disconnect': 'Disconnected a tracker account',
    'tracker.device_add': 'Added a tracker', 'tracker.device_remove': 'Removed a tracker',
    'telegram.code': 'Made a Telegram code', 'telegram.connect': 'Connected Telegram', 'telegram.disconnect': 'Disconnected Telegram',
  } as Record<string, string>,
}

interface Entry { id: number; at: number; username: string | null; role: string; action: string; target: string; details: string; ip: string | null }
interface Answer { entries: Entry[]; next: number | null; people: { username: string; name: string }[]; kinds: string[] }

const field = 'min-h-10 w-full rounded-[12px] border border-line bg-chip px-3 text-[14px] text-ink outline-none focus-visible:border-amber'
const label = 'flex min-w-0 flex-1 basis-[150px] flex-col gap-1 text-[13px] font-bold'
const cell = 'border-t border-line px-2 py-2 align-top'
const errText = (e: unknown) => e instanceof Error ? e.message : String(e)
const when = new Intl.DateTimeFormat('en-GB', { timeZone: 'Europe/Riga', day: '2-digit', month: '2-digit', year: 'numeric', hour: '2-digit', minute: '2-digit', second: '2-digit' })
const nothing = { person: '', kind: '', start: '', end: '' }

/** companies: only for FleetMind staff, who choose one of them. */
export function AuditLog({ companies }: { companies?: { id: string; name: string }[] }) {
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
      if (n === asked.current) { setErr(`${TEXT.loadError} ${errText(e)}`); if (!before) setD(old => old && { ...old, entries: [], next: null }) }
    } finally { if (n === asked.current) setBusy(null) }
  }
  // eslint-disable-next-line react-hooks/exhaustive-deps
  useEffect(() => { void read(); return () => { asked.current++ } }, [query])

  async function csv() {
    setBusy('csv'); setErr(null)
    try {
      const res = await fetch(`${API}/api/audit.csv?${query}`, { headers: authHeaders() })
      if (!res.ok) throw new Error(TEXT.status(res.status))
      const a = document.createElement('a')
      a.href = URL.createObjectURL(await res.blob())
      a.download = 'fleetmind-audit-log.csv'
      a.click()
      setTimeout(() => URL.revokeObjectURL(a.href), 1000)
    } catch (e) { setErr(`${TEXT.csvError} ${errText(e)}`) }
    finally { setBusy(b => b === 'csv' ? null : b) }
  }

  const set = (k: keyof typeof f) => (e: { target: { value: string } }) => setF({ ...f, [k]: e.target.value })
  const names = Object.fromEntries((d?.people ?? []).map(p => [p.username, p.name]))
  const who = (e: Entry) => e.role === 'ai' ? TEXT.ai : e.role === 'superadmin' ? TEXT.support : e.username ? names[e.username] ?? e.username : TEXT.unknown
  return (
    <Panel aria-label={TEXT.title} className="flex flex-col gap-4 rounded-[18px] bg-[var(--fm-solid)] p-5 lg:col-span-2">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="text-[18px] font-extrabold">{TEXT.title}</h2>
          <p className="mt-0.5 text-[13px] text-muted-ink">{companies ? TEXT.helpStaff : TEXT.help}</p>
        </div>
        <Btn onClick={csv} disabled={busy !== null || !d?.entries.length}><Download className="size-4" />{busy === 'csv' ? TEXT.preparing : TEXT.csv}</Btn>
      </div>
      <div className="flex flex-wrap gap-3">
        {companies && (
          <label className={label}>{TEXT.company}
            <select className={field} value={company} onChange={e => { setCompany(e.target.value); setF({ ...f, person: '' }) }}>
              <option value="">{TEXT.staffOnly}</option>
              {companies.map(c => <option key={c.id} value={c.id}>{c.name}</option>)}
            </select>
          </label>
        )}
        <label className={label}>{TEXT.person}
          <select className={field} value={f.person} onChange={set('person')}>
            <option value="">{TEXT.everyone}</option>
            {d?.people.map(p => <option key={p.username} value={p.username}>{p.name} ({p.username})</option>)}
            {(!companies || company) && <><option value="@ai">{TEXT.ai}</option><option value="@staff">{TEXT.support}</option></>}
          </select>
        </label>
        <label className={label}>{TEXT.kind}
          <select className={field} value={f.kind} onChange={set('kind')}>
            <option value="">{TEXT.allKinds}</option>
            {d?.kinds.map(k => <option key={k} value={k}>{TEXT.kinds[k] ?? k}</option>)}
          </select>
        </label>
        <label className={label}>{TEXT.from}<input type="date" className={field} value={f.start} max={f.end || undefined} onChange={set('start')} /></label>
        <label className={label}>{TEXT.to}<input type="date" className={field} value={f.end} min={f.start || undefined} onChange={set('end')} /></label>
      </div>
      {err && <p role="alert" className="text-[13px] font-semibold text-act-text">{err}</p>}
      {!d ? !err && <p className="text-[13px] text-muted-ink">{TEXT.loading}</p> : !d.entries.length ? !err && <p className="text-[13px] text-muted-ink">{busy === 'list' ? TEXT.loading : TEXT.empty}</p> : (
        <div className="scroll-thin max-h-[480px] overflow-auto" tabIndex={0} role="region" aria-label={TEXT.title} aria-busy={busy === 'list'}>
          <table className="w-full min-w-[640px] text-[13px]">
            <thead><tr>{[TEXT.time, TEXT.who, TEXT.what, TEXT.target, TEXT.details].map(h => (
              <th key={h} scope="col" className="px-2 py-2 text-left text-[12px] font-bold whitespace-nowrap text-muted-ink">{h}</th>))}</tr></thead>
            <tbody>
              {d.entries.map(e => (
                <tr key={e.id}>
                  <td className={`${cell} num whitespace-nowrap`}>{when.format(e.at * 1000)}</td>
                  <td className={cell}><b className="break-words">{who(e)}</b>{e.username && <div className="break-all text-muted-ink">{e.username}</div>}</td>
                  <td className={cell}>{e.action === 'login.failed' ? <Badge tone="watch">{TEXT.actions[e.action]}</Badge> : TEXT.actions[e.action] ?? e.action}</td>
                  <td className={`${cell} [overflow-wrap:anywhere]`}>{e.target}</td>
                  <td className={`${cell} [overflow-wrap:anywhere]`}>{e.details}{e.ip && <div className="text-muted-ink">{TEXT.address(e.ip)}</div>}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {d?.next && <Btn className="self-center" disabled={busy !== null} onClick={() => read(d.next!)}>{busy === 'list' ? TEXT.loading : TEXT.more}</Btn>}
    </Panel>
  )
}
