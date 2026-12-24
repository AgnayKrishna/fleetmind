// What Claude costs. AiCosts: every company, per month, day and reason (super admin, Companies page). AiToday: a company
// admin's own use today, next to the limit (Settings). GET /api/ai/usage, /api/ai/today. Prompts and answers are never kept.
import { useEffect, useState, type ReactNode } from 'react'
import { api } from '@/lib/api'
import { Badge, Panel } from '@/components/fm'

const TEXT = {
  title: 'AI costs',
  help: 'Every call to Claude: which company, why and what it cost. What was asked and answered is never kept.',
  month: 'Month',
  loadError: "Couldn't load the AI costs:",
  loading: 'Loading…',
  empty: 'No calls to Claude in this month.',
  company: 'Company', day: 'Day', reason: 'Reason', calls: 'Calls', failed: 'Not usable', overLimit: 'Stopped by the limit', tokens: 'Tokens', cost: 'Cost',
  what: 'What happened', times: 'Times',
  total: 'Total',
  subscription: (usd: string) => `Of this, ${usd} ran on FleetMind's own Claude subscription: counted at list price, not billed per call.`,
  perCompany: 'Per company', perDay: 'Per day', perReason: 'Why Claude was asked', failures: 'Calls without a usable answer',
  reasons: { breakdown: 'Breakdown', urgent_order: 'Urgent order', 'order message': 'Order message', chat: 'Chat', 'sales draft': 'Sales e-mail draft' } as Record<string, string>,
  outcomes: { open: 'Still running, or cut off by a restart', rejected: 'Answer failed a check', refused: 'Claude declined', timeout: 'No answer in time', error: 'Error', cap: 'Daily limit reached' } as Record<string, string>,
  today: (spent: string, cap: string) => `Used today: ${spent} of ${cap}`,
  todayOff: (spent: string) => `Used today: ${spent}. Claude is off for your company.`,
  todayCalls: (n: number, failed: number) => `${n === 1 ? '1 call' : `${n} calls`}${failed ? `, ${failed} without a usable answer` : ''}. The day starts again at midnight.`,
  todayStopped: 'The limit was reached today, so the rules answered instead.',
  todayAlsoChat: 'The chat counts too.',
}

interface Sums { company: string; name: string; calls: number; failed: number; over_limit: number; tokens: number; cost_usd: number; subscription_usd: number }
interface Usage {
  month: string; months: string[]; companies: Sums[]; days: (Sums & { day: string })[]; reasons: (Sums & { reason: string })[]
  failures: { company: string; name: string; outcome: string; why: string | null; calls: number }[]
}

const usd = (n: number) => `$${n.toFixed(n === 0 || n >= 1 ? 2 : 4)}`
const errText = (e: unknown) => e instanceof Error ? e.message : String(e)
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
    <Panel aria-label={TEXT.title} className="flex flex-col gap-4 rounded-[18px] bg-[var(--fm-solid)] p-5">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h2 className="text-[18px] font-extrabold">{TEXT.title}</h2>
          <p className="mt-0.5 text-[13px] text-muted-ink">{TEXT.help}</p>
        </div>
        {d && (
          <label className="flex flex-col gap-1 text-[13px] font-bold">{TEXT.month}
            <select value={d.month} onChange={e => setMonth(e.target.value)}
              className="min-h-10 rounded-[12px] border border-line bg-chip px-3 text-[14px] text-ink outline-none focus-visible:border-amber">
              {d.months.map(m => <option key={m} value={m}>{m}</option>)}
            </select>
          </label>
        )}
      </div>
      {err && <p role="alert" className="text-[13px] font-semibold text-act-text">{TEXT.loadError} {err}</p>}
      {!d ? !err && <p className="text-[13px] text-muted-ink">{TEXT.loading}</p> : !d.companies.length ? <p className="text-[13px] text-muted-ink">{TEXT.empty}</p> : (
        <>
          <div>
            <p className="text-[14px]"><b>{TEXT.total}: <span className="num text-[20px]">{usd(sum('cost_usd'))}</span></b> <span className="text-muted-ink">{TEXT.calls}: {sum('calls')}</span></p>
            {sum('subscription_usd') > 0 && <p className="text-[13px] text-muted-ink">{TEXT.subscription(usd(sum('subscription_usd')))}</p>}
          </div>
          <Table title={TEXT.perCompany} head={[TEXT.company, TEXT.calls, TEXT.failed, TEXT.overLimit, TEXT.tokens, TEXT.cost]}
            rows={d.companies.map(c => ({ key: c.company, cells: [<b className="break-words">{c.name}</b>, c.calls, failed(c), c.over_limit, c.tokens.toLocaleString('en-GB'), usd(c.cost_usd)] }))} />
          <div className="grid gap-4 xl:grid-cols-2">
            <Table title={TEXT.perDay} head={[TEXT.day, TEXT.company, TEXT.calls, TEXT.failed, TEXT.cost]}
              rows={d.days.map(c => ({ key: c.day + c.company, cells: [c.day, c.name, c.calls, failed(c), usd(c.cost_usd)] }))} />
            <Table title={TEXT.perReason} head={[TEXT.company, TEXT.reason, TEXT.calls, TEXT.failed, TEXT.cost]}
              rows={d.reasons.map(c => ({ key: c.company + c.reason, cells: [c.name, TEXT.reasons[c.reason] ?? c.reason, c.calls, failed(c), usd(c.cost_usd)] }))} />
          </div>
          {d.failures.length > 0 && <Table title={TEXT.failures} head={[TEXT.company, TEXT.what, TEXT.times]}
            rows={d.failures.map(f => ({ key: f.company + f.outcome + f.why, cells: [f.name, `${TEXT.outcomes[f.outcome] ?? f.outcome}${f.why ? ` (${f.why})` : ''}`, f.calls] }))} />}
        </>
      )}
    </Panel>
  )
}

interface Today { spent_usd: number; cap_usd: number; calls: number; failed: number; over_limit: number }

/** cap: the saved limit, so the line is read again when it changes. */
export function AiToday({ cap }: { cap: number }) {
  const [d, setD] = useState<Today | null>(null)
  const [err, setErr] = useState<string | null>(null)
  useEffect(() => {
    api<Today>('/api/ai/today').then(x => { setD(x); setErr(null) }).catch(e => setErr(errText(e)))
  }, [cap])
  if (err) return <p role="alert" className="text-[13px] text-act-text">{TEXT.loadError} {err}</p>
  if (!d) return null
  return (
    <div className="text-[13px]">
      <p className="font-bold">{d.cap_usd ? TEXT.today(usd(d.spent_usd), usd(d.cap_usd)) : TEXT.todayOff(usd(d.spent_usd))}</p>
      <p className="text-muted-ink">{TEXT.todayCalls(d.calls, d.failed)} {TEXT.todayAlsoChat}</p>
      {d.over_limit > 0 && <p className="text-watch-text">{TEXT.todayStopped}</p>}
    </div>
  )
}
