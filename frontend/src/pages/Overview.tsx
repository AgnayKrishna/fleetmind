// Super admin overview (design/reference/super-admin.reference.html). Real data where the backend has
// it (this company, its vehicles, AI decisions and undos, AI usage cost, routing / weather / AI health,
// users, company settings). Everything else is clearly labelled sample data.
// Super admins support companies; they never approve or undo a company's decisions.
import { useEffect, useState } from 'react'
import { euro, pick, t, tr } from '@/i18n'
import { api } from '@/lib/api'
import { eur, signalText, sourceLabel } from '@/lib/fleet'
import type { FleetState } from '@/lib/types'
import { cn } from '@/lib/utils'
import { Panel, SampleTag } from '@/components/fm'

type Health = 'ok' | 'watch' | 'act' | 'trial'
const HEALTH: Record<Health, { tint: string; text: string; dot: string }> = {
  ok: { tint: 'var(--fm-good-tint)', text: 'var(--fm-good-text)', dot: 'var(--fm-good)' },
  watch: { tint: 'var(--fm-watch-tint)', text: 'var(--fm-watch-text)', dot: 'var(--fm-watch)' },
  act: { tint: 'var(--fm-act-tint)', text: 'var(--fm-act-text)', dot: 'var(--fm-act)' },
  trial: { tint: 'var(--fm-load-tint)', text: 'var(--fm-load-text)', dot: 'var(--fm-load)' },
}

interface CompanyRow {
  name: string; city: string; users: number | null; plan: string; vehicles: number; monthly: number | null
  source: string; decisions: number; ai: string | number; health: Health; sample: boolean
}

// Made-up customers so the table shows what a real platform looks like. Labelled "Sample data".
const SAMPLE_COMPANIES: CompanyRow[] = [
  { name: 'Kurzeme Logistika', city: 'Liepaja', users: 4, plan: 'Full', vehicles: 22, monthly: 770, source: 'Mapon API', decisions: 98, ai: 33, health: 'ok', sample: true },
  { name: 'Daugava Trans', city: 'Daugavpils', users: 3, plan: 'Mapon', vehicles: 18, monthly: 450, source: 'Mapon API', decisions: 61, ai: 22, health: 'watch', sample: true },
  { name: 'Vidzeme Piegade', city: 'Valmiera', users: 2, plan: 'Full', vehicles: 9, monthly: 315, source: 'phone', decisions: 40, ai: 12, health: 'ok', sample: true },
  { name: 'Riga Fresh Vans', city: 'Riga', users: 3, plan: 'Trial', vehicles: 12, monthly: 0, source: 'phone', decisions: 55, ai: 9, health: 'trial', sample: true },
  { name: 'Ogre Buvmateriali', city: 'Ogre', users: 2, plan: 'Founding', vehicles: 14, monthly: 350, source: 'Navirec API', decisions: 47, ai: 15, health: 'ok', sample: true },
]

interface Settings { approval_limit_eur: number; company_name: string }
interface UserRow { username: string; name: string; role: string; trucks: string[] | null }

function providerNote(s: FleetState, p: 'tomtom' | 'here' | 'osrm') {
  const ok = s.routing[`${p}_ok`] ?? 0, fail = s.routing[`${p}_fail`] ?? 0
  const m = t.platform
  const inChain =s.map.chain?.includes(p)
  if (!inChain) return { note: m.noKey, dot: 'var(--fm-park-dot)' }
  if (!ok && !fail) return { note: s.map.chain?.[0] === p ? m.ready : m.standby, dot: 'var(--fm-park-dot)' }
  const rate = fail / (ok + fail)
  return { note: m.okFailed(ok, fail), dot: rate > 0.3 ? 'var(--fm-act)' : rate > 0.05 ? 'var(--fm-watch)' : 'var(--fm-good)' }
}

export function OverviewPage({ state }: { state: FleetState }) {
  const m = t.platform
  const [filter, setFilter] = useState<'all' | 'ok' | 'watch' | 'trial'>('all')
  const [settings, setSettings] = useState<Settings | null>(null)
  const [users, setUsers] = useState<UserRow[] | null>(null)
  useEffect(() => {
    api<{ settings: Settings }>('/api/settings').then(d => setSettings(d.settings)).catch(() => {})
    api<{ users: UserRow[] }>('/api/users').then(d => setUsers(d.users)).catch(() => {})
  }, [])

  const k = state.kpi
  const undone = state.actions.filter(a => a.state === 'undone').length
  const decisions = k.auto_decisions + k.approvals_done
  const usage = state.agents.usage
  const aiCost = state.agents.mode === 'api' && usage ? `$${usage.cost_usd.toFixed(2)}` : '$0'
  const broken = state.vehicles.filter(v => v.status === 'broken').length
  const silent = state.vehicles.filter(v => signalText(v)).length
  const basicRoutes = state.vehicles.filter(v => v.route_source === 'fallback').length
  const aiDown = state.agents.mode !== 'rules' && state.agents.errors > 0 && !!state.agents.last_error
  const ownHealth: Health = aiDown || basicRoutes > 2 ? 'act' : broken || state.approvals.length > 2 ? 'watch' : 'ok'

  const own: CompanyRow = {
    name: state.company.name, city: 'Riga', users: users ? users.filter(u => u.role !== 'superadmin').length : null, plan: 'Demo',
    vehicles: state.vehicles.length, monthly: null, source: sourceLabel(state), decisions, ai: aiCost, health: ownHealth, sample: false,
  }
  const rows = [own, ...SAMPLE_COMPANIES].filter(c => filter === 'all' || (filter === 'watch' ? c.health === 'watch' || c.health === 'act' : c.health === filter))

  const tiles: { label: string; value: string; note: string; tone?: 'good' | 'watch'; sample?: boolean }[] = [
    { label: m.tile.companies, value: '1', note: m.plusSamples(SAMPLE_COMPANIES.length) },
    { label: m.tile.vehicles, value: String(state.vehicles.length), tone: broken || silent ? 'watch' : 'good',
      note: broken ? m.brokenNow(broken) : silent ? m.silent(silent) : state.company.mode === 'live' ? m.reporting : m.simulated },
    { label: m.tile.revenue, value: euro(4960), note: m.vsLastMonth(`+${euro(1120)}`), tone: 'good', sample: true },
    { label: m.tile.aiCost, value: aiCost, note: state.agents.mode === 'api' ? m.apiCalls(state.agents.calls) : state.agents.mode === 'rules' ? m.rulesFree : m.claudeCode },
    { label: m.tile.decisions, value: String(decisions), note: m.undone(undone) },
    { label: m.tile.uptime, value: '99.96%', note: m.incidents(1), sample: true },
  ]

  const services: { name: string; note: string; dot: string }[] = [
      { name: m.service.tomtom, ...providerNote(state, 'tomtom') },
      { name: m.service.here, ...providerNote(state, 'here') },
      { name: m.service.osrm, ...providerNote(state, 'osrm') },
      { name: m.service.weather, note: state.weather.source === 'offline default' ? m.weatherDefault : m.weatherOk(tr(state.weather.text)),
        dot: state.weather.source === 'offline default' ? 'var(--fm-watch)' : 'var(--fm-good)' },
      { name: m.service.claude, note: state.agents.mode === 'rules' ? m.claudeOff : aiDown ? m.claudeErrors(state.agents.errors) : m.claudeOk(state.agents.calls),
        dot: state.agents.mode === 'rules' ? 'var(--fm-park-dot)' : aiDown ? 'var(--fm-act)' : 'var(--fm-good)' },
      { name: m.service.telegram, note: m.notConnected, dot: 'var(--fm-park-dot)' },
    ]

  const alerts: { title: string; body: string; tone: 'act' | 'watch' | 'plain'; sample?: boolean }[] = []
  if (aiDown) alerts.push({ title: m.aiDown(state.company.name), body: m.rulesRun(tr(state.agents.last_error ?? '')), tone: 'act' })
  if (basicRoutes) alerts.push({ title: m.basicRoutes(basicRoutes), body: m.basicRoutesHelp, tone: 'watch' })
  if (state.approvals.length) alerts.push({ title: m.waiting(state.approvals.length, state.company.name),
    body: m.waitingHelp(state.me.admin_name), tone: 'plain' })
  if (k.auto_decisions >= 10 && undone / k.auto_decisions > 0.15)
    alerts.push({ title: m.undoRate(state.company.name, Math.round((100 * undone) / k.auto_decisions)), body: m.undoRateHelp, tone: 'plain' })
  alerts.push({ title: m.trialEnds('Riga Fresh Vans', 3), body: m.trialHelp(55, 4), tone: 'plain', sample: true })

  const tone = { act: 'bg-act-tint text-act-text', watch: 'bg-watch-tint text-watch-text', plain: 'bg-chip text-ink' }
  const COLS = 'grid-cols-[1.6fr_0.8fr_0.7fr_0.8fr_1fr_0.9fr_0.9fr_1fr]'

  return (
    <div className="grid min-h-0 flex-1 grid-cols-[minmax(0,1fr)] gap-5 overflow-y-auto xl:grid-cols-[minmax(0,1fr)_380px] xl:grid-rows-[auto_minmax(0,1fr)] xl:overflow-visible">
      <section aria-label={m.totals} className="grid grid-cols-2 gap-3 sm:grid-cols-3 xl:col-span-2 xl:grid-cols-6">
        {tiles.map(x => (
          <Panel key={x.label} className="rounded-[14px] bg-[var(--fm-solid)] px-4 py-3.5">
            <div className="flex flex-wrap items-center justify-between gap-x-2 gap-y-1 text-[13px] font-bold text-muted-ink">{x.label}{x.sample && <SampleTag />}</div>
            <div className="num mt-1 text-[24px]">{x.value}</div>
            <div className={cn('mt-0.5 text-[12px] font-bold', x.tone === 'good' ? 'text-good-text' : x.tone === 'watch' ? 'text-watch-text' : 'text-[var(--fm-park-text)]')}>{x.note}</div>
          </Panel>
        ))}
      </section>

      <Panel aria-label={m.customers} className="flex min-h-[360px] flex-col overflow-hidden rounded-[18px] bg-[var(--fm-solid)]">
        <div className="flex flex-wrap items-center gap-3 border-b border-line px-5 py-4">
          <h1 className="text-[20px] font-extrabold">{m.companies}</h1>
          <div role="group" aria-label={m.filter} className="flex flex-wrap gap-1.5">
            {(['all', 'ok', 'watch', 'trial'] as const).map(key => (
              <button key={key} onClick={() => setFilter(key)} aria-pressed={filter === key}
                className={cn('h-8 rounded-full px-3 text-[13px] font-bold', filter === key ? 'bg-ink text-[var(--fm-solid)]' : 'bg-[var(--fm-solid)] text-ink shadow-[inset_0_0_0_1px_var(--fm-line)]')}>
                {m.filters[key]}
              </button>
            ))}
          </div>
        </div>
        <div className="scroll-thin min-h-0 flex-1 overflow-auto" tabIndex={0} role="region" aria-label={m.companies}>
          <div role="table" aria-label={m.companies} className="min-w-[860px]">
            <div role="row" className={cn('grid h-10 items-center gap-2.5 border-b border-line bg-[color-mix(in_srgb,var(--fm-solid),var(--fm-ink)_2%)] px-5 text-[12px] font-bold text-muted-ink', COLS)}>
              {[m.col.company, m.col.plan, m.col.vehicles, m.col.monthly, m.col.tracker, m.col.decisions, m.col.cost, m.col.health].map(h => <span role="columnheader" key={h}>{h}</span>)}
            </div>
            {rows.map(r => {
              const h = HEALTH[r.health]
              return (
                <div role="row" key={r.name} className={cn('grid min-h-[54px] items-center gap-2.5 border-b border-[color-mix(in_srgb,var(--fm-line)_50%,transparent)] px-5 py-1.5 text-[14px]', COLS, r.sample && 'text-[var(--fm-park-text)]')}>
                  <span role="cell"><b className="text-ink">{r.name}</b>{r.sample && <> <SampleTag /></>}<br /><span className="text-[12px] text-muted-ink">{r.city} · {r.users == null ? m.usersLoading : m.users(r.users)}</span></span>
                  <span role="cell"><span className={cn('rounded-full px-2 py-0.5 text-[12px] font-bold', r.plan === 'Founding' ? 'bg-amber-tint text-amber-text' : r.plan === 'Trial' ? 'bg-load-tint text-load-text' : 'bg-chip')}>{pick(m.plan, r.plan) ?? r.plan}</span></span>
                  <span role="cell" className="font-bold">{r.vehicles}</span>
                  <span role="cell">{eur(r.monthly)}</span>
                  <span role="cell">{r.source === 'phone' ? m.phoneApp : r.source}</span>
                  <span role="cell">{r.decisions}</span>
                  <span role="cell">{typeof r.ai === 'number' ? euro(r.ai) : r.ai}</span>
                  <span role="cell"><span className="inline-flex items-center gap-1.5 rounded-full px-2.5 py-1 text-[12px] font-bold" style={{ background: h.tint, color: h.text }}>
                    <span className="size-[7px] rounded-full" style={{ background: h.dot }} />{m.health[r.health]}</span></span>
                </div>
              )
            })}
          </div>
        </div>
        {settings && (
          <div className="border-t border-line px-5 py-3 text-[13px] text-muted-ink">
            <b className="text-ink">{m.settingsOf(settings.company_name)}</b> {m.limit(eur(settings.approval_limit_eur))}
            {users && <>, {users.filter(u => u.role === 'employee').map(u => m.looksAfter(u.name, u.trucks?.length ?? 0)).join('; ')}</>}.
          </div>
        )}
      </Panel>

      <aside className="flex min-h-0 flex-col gap-4">
        <Panel aria-label={m.integrations} className="rounded-[18px] bg-[var(--fm-solid)] p-[18px]">
          <h2 className="mb-3 text-[16px] font-extrabold">{m.integrations}</h2>
          <ul>
            {services.map(sv => (
              <li key={sv.name} className="flex items-center gap-2.5 border-b border-[color-mix(in_srgb,var(--fm-line)_50%,transparent)] py-2 text-[14px] last:border-0">
                <span className="size-2 shrink-0 rounded-full" style={{ background: sv.dot }} />
                <span className="flex-1 font-bold">{sv.name}</span>
                <span className="text-right text-[13px] text-muted-ink">{sv.note}</span>
              </li>
            ))}
          </ul>
        </Panel>
        <Panel aria-label={m.attention} className="flex min-h-0 flex-1 flex-col gap-2.5 rounded-[18px] bg-[var(--fm-solid)] p-[18px]">
          <h2 className="text-[16px] font-extrabold">{m.attention}</h2>
          <ul className="scroll-thin flex min-h-0 flex-col gap-2.5 xl:overflow-y-auto">
            {alerts.map(a => (
              <li key={a.title} className={cn('rounded-[12px] p-3', tone[a.tone])}>
                <div className="flex items-center justify-between gap-2 text-[14px] font-extrabold">{a.title}{a.sample && <SampleTag />}</div>
                <div className="mt-0.5 text-[13px] text-[var(--fm-park-text)]">{a.body}</div>
              </li>
            ))}
          </ul>
        </Panel>
      </aside>
    </div>
  )
}
