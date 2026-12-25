// What Claude costs. AiCosts: every company, per month, day and reason (super admin, Companies page). AiToday: a company
// admin's own use today, next to the limit (Settings). GET /api/ai/usage, /api/ai/today. Prompts and answers are never kept.
import { useEffect, useState, type ReactNode } from 'react'
import { date, num, pick, t, tr } from '@/i18n'
import { api } from '@/lib/api'
import { Badge, Panel } from '@/components/fm'

interface Sums { company: string; name: string; calls: number; failed: number; over_limit: number; tokens: number; cost_usd: number; subscription_usd: number }
interface Usage {
  month: string; months: string[]; companies: Sums[]; days: (Sums & { day: string })[]; reasons: (Sums & { reason: string })[]
  failures: { company: string; name: string; outcome: string; why: string | null; calls: number }[]
}

const usd = (n: number) => `$${num(n, n === 0 || n >= 1 ? 2 : 4)}`
const errText = (e: unknown) => e instanceof Error ? e.message : String(e)
/** A company's own name stays as it is; "@..." is FleetMind itself. */
const nameOf = (c: { company: string; name: string }) => c.company.startsWith('@') ? tr(c.name) : c.name
const th = 'px-2 py-2 text-left text-[12px] font-bold text-muted-ink whitespace-nowrap'
const td = 'px-2 py-2 border-t border-line align-top'

function Table({ title, head, rows }: { title: string; head: string[]; rows: { key: string; cells: ReactNode[] }[] }) {
  return (
    <div>
      <h3 className="mb-1 text-[14px] font-extrabold">{title}</h3>
      <div className="scroll-thin max-h-[360px] overflow-auto" tabIndex={0} role="region" aria-label={title}>
        <table className="w-full min-w-[420px] text-[13px]">
          <thead><tr>{head.map(h => <th key={h} scope="col" className={th}>{h}</th>)}</tr></thead>
          <tbody>{rows.map(r => <tr key={r.key}>{r.cells.map((c, i) => <td key={i} className={td}>{c}</td>)}</tr>)}</tbody>
        </table>
      </div>
    </div>
  )
}

export function AiCosts() {
  const m = t.logs.costs
  const [month, setMonth] = useState('')
  const [d, setD] = useState<Usage | null>(null)
  const [err, setErr] = useState<string | null>(null)
  useEffect(() => {
    let live = true                      // an older answer must not replace the month chosen last
    api<Usage>(`/api/ai/usage${month ? `?month=${month}` : ''}`)
      .then(x => { if (live) { setD(x); setErr(null) } }).catch(e => { if (live) setErr(errText(e)) })
    return () => { live = false }
  }, [month])

  const sum = (k: 'calls' | 'tokens' | 'cost_usd' | 'subscription_usd') => d?.companies.reduce((n, c) => n + c[k], 0) ?? 0
  const failed = (s: Sums) => s.failed ? <Badge tone="watch">{s.failed}</Badge> : 0
  return (
    <Panel aria-label={m.title} className="flex flex-col gap-4 rounded-[18px] bg-[var(--fm-solid)] p-5">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h2 className="text-[18px] font-extrabold">{m.title}</h2>
          <p className="mt-0.5 text-[13px] text-muted-ink">{m.help}</p>
        </div>
        {d && (
          <label className="flex flex-col gap-1 text-[13px] font-bold">{m.month}
            <select value={d.month} onChange={e => setMonth(e.target.value)}
              className="min-h-10 rounded-[12px] border border-line bg-chip px-3 text-[14px] text-ink outline-none focus-visible:border-amber">
              {d.months.map(x => <option key={x} value={x}>{date(`${x}-01`, { month: 'long', year: 'numeric' })}</option>)}
            </select>
          </label>
        )}
      </div>
      {err && <p role="alert" className="text-[13px] font-semibold text-act-text">{m.cantLoad(err)}</p>}
      {!d ? !err && <p className="text-[13px] text-muted-ink">{t.common.loading}</p> : !d.companies.length ? <p className="text-[13px] text-muted-ink">{m.empty}</p> : (
        <>
          <div>
            <p className="text-[14px]"><b>{m.total}: <span className="num text-[20px]">{usd(sum('cost_usd'))}</span></b> <span className="text-muted-ink">{m.calls}: {sum('calls')}</span></p>
            {sum('subscription_usd') > 0 && <p className="text-[13px] text-muted-ink">{m.subscription(usd(sum('subscription_usd')))}</p>}
          </div>
          <Table title={m.perCompany} head={[m.company, m.calls, m.failed, m.overLimit, m.tokens, m.cost]}
            rows={d.companies.map(c => ({ key: c.company, cells: [<b className="break-words">{nameOf(c)}</b>, c.calls, failed(c), c.over_limit, num(c.tokens), usd(c.cost_usd)] }))} />
          <div className="grid grid-cols-[minmax(0,1fr)] gap-4 xl:grid-cols-2">
            <Table title={m.perDay} head={[m.day, m.company, m.calls, m.failed, m.cost]}
              rows={d.days.map(c => ({ key: c.day + c.company, cells: [date(c.day), nameOf(c), c.calls, failed(c), usd(c.cost_usd)] }))} />
            <Table title={m.perReason} head={[m.company, m.reason, m.calls, m.failed, m.cost]}
              rows={d.reasons.map(c => ({ key: c.company + c.reason, cells: [nameOf(c), pick(m.reasons, c.reason) ?? c.reason, c.calls, failed(c), usd(c.cost_usd)] }))} />
          </div>
          {d.failures.length > 0 && <Table title={m.failures} head={[m.company, m.what, m.times]}
            rows={d.failures.map(f => ({ key: f.company + f.outcome + f.why, cells: [nameOf(f), `${pick(m.outcomes, f.outcome) ?? f.outcome}${f.why ? ` (${tr(f.why)})` : ''}`, f.calls] }))} />}
        </>
      )}
    </Panel>
  )
}

interface Today { spent_usd: number; cap_usd: number; calls: number; failed: number; over_limit: number }

/** cap: the saved limit, so the line is read again when it changes. */
export function AiToday({ cap }: { cap: number }) {
  const m = t.logs.costs
  const [d, setD] = useState<Today | null>(null)
  const [err, setErr] = useState<string | null>(null)
  useEffect(() => {
    api<Today>('/api/ai/today').then(x => { setD(x); setErr(null) }).catch(e => setErr(errText(e)))
  }, [cap])
  if (err) return <p role="alert" className="text-[13px] text-act-text">{m.cantLoad(err)}</p>
  if (!d) return null
  return (
    <div className="text-[13px]">
      <p className="font-bold">{d.cap_usd ? m.today(usd(d.spent_usd), usd(d.cap_usd)) : m.todayOff(usd(d.spent_usd))}</p>
      <p className="text-muted-ink">{m.todayCalls(d.calls, d.failed)} {m.todayAlsoChat}</p>
      {d.over_limit > 0 && <p className="text-watch-text">{m.todayStopped}</p>}
    </div>
  )
}
