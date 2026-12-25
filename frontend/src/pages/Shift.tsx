// Dispatcher home, "My shift" (design/reference/dispatcher-shift.reference.html): their assigned trucks,
// Needs you with approvals up to their limit (bigger ones go to the company admin), and driver messages.
import { MessageSquare } from 'lucide-react'
import { t, tr } from '@/i18n'
import { attention, doing, eur, hhmm, hmin, nextStopText, signalText, statusOf, VEHICLE_COLOR, type AttentionItem } from '@/lib/fleet'
import type { Approval, DriverHours, FleetState, LogEntry } from '@/lib/types'
import { cn } from '@/lib/utils'
import { Btn, Panel, SampleTag, StatusChip } from '@/components/fm'
import { ProblemDetails } from '@/components/NeedsYou'

/** Driving-time co-pilot for one driver (EU 561/2006): left today, left this week, next stop. */
function HoursLine({ h }: { h: DriverHours }) {
  const tone = h.level === 'ok' ? 'text-muted-ink' : h.level === 'soon' ? 'font-bold text-watch-text' : 'font-bold text-act-text'
  const a = t.activity
  const full = `${a.hours(hmin(h.drive_left_today_min), hmin(h.daily_limit_min), hmin(h.drive_left_week_min))}${h.fortnight_binds ? ` ${a.fortnight}` : ''}. `
    + `${a.next(nextStopText(h))}${h.extensions_left ? ` ${a.longDays(h.extensions_left)}` : ''}`
    + ` ${a.weeklyRestBy(tr(h.weekly_rest.due_by_str))}${h.warning ? ` ${tr(h.warning.text)}` : ''}`
  return (
    <span className={cn('basis-full pl-8 text-[12px] max-sm:order-2 sm:truncate', tone)} title={full}>
      {h.warning && h.level !== 'ok' ? tr(h.warning.text)
        : `${a.hoursShort(hmin(h.drive_left_today_min), hmin(h.drive_left_week_min))} · ${nextStopText(h)}`}
    </span>
  )
}

export function ShiftPage({ state, log, onSelectVehicle, onReview, onAttention, onMessage }: {
  state: FleetState
  log: LogEntry[]
  onSelectVehicle: (id: string) => void
  onReview: (a: Approval) => void
  onAttention: (it: AttentionItem) => void | Promise<void>
  onMessage: (vehicle: string) => void
}) {
  const mine = new Set(state.me.trucks ?? state.vehicles.map(v => v.id))
  const trucks = state.vehicles.filter(v => mine.has(v.id))
    .sort((a, b) => ['act', 'risk', 'loading', 'route', 'parked', 'nosignal'].indexOf(statusOf(a)) - ['act', 'risk', 'loading', 'route', 'parked', 'nosignal'].indexOf(statusOf(b)) || a.id.localeCompare(b.id))
  const limit = state.me.approval_limit_eur
  const admin = state.me.admin_name
  const about = (text: string) => [...mine].some(id => text.includes(id))
  const approvals = state.approvals.filter(a => about(`${a.title} ${a.summary}`) || a.can_decide)
  // breakdown problem cards stay even when their fix is an approval: they list the affected deliveries
  const others = attention(state, true).filter(it => (it.action?.kind !== 'approval' || it.deliveries)
    && (!it.vehicle || mine.has(it.vehicle)))
  const msgs = log.filter(e => e.agent === 'Fleet manager' && /messaged the driver of|reported a problem on/.test(e.text) && about(e.text))
    .slice(-30).reverse()

  return (
    <div className="grid min-h-0 flex-1 grid-cols-[minmax(0,1fr)] gap-5 overflow-y-auto max-lg:auto-rows-min lg:grid-cols-[320px_minmax(0,1fr)_340px] lg:overflow-visible xl:grid-cols-[360px_minmax(0,1fr)_380px]">
      <Panel aria-label={t.activity.myTrucks} className="flex min-h-0 flex-col gap-2 rounded-[18px] bg-[var(--fm-solid)] p-[18px]">
        <div className="flex items-baseline justify-between">
          <h2 className="text-[18px] font-extrabold">{t.activity.myTrucks}</h2>
          <span className="text-[13px] text-muted-ink">{t.activity.trucksOf(trucks.length, state.vehicles.length)}</span>
        </div>
        <p className="mb-1.5 text-[13px] text-muted-ink">{t.activity.assignedToYou(admin)}</p>
        <ul className="scroll-thin -mx-1 flex min-h-0 flex-col gap-0.5 px-1 lg:overflow-y-auto">
          {trucks.length === 0 && <li className="py-3 text-[13px] text-muted-ink">{t.activity.noTrucks}</li>}
          {trucks.map(v => {
            const st = statusOf(v)
            return (
              <li key={v.id} className={cn('group flex items-center rounded-[10px] hover:bg-chip', st === 'act' && 'bg-[color-mix(in_srgb,var(--fm-act-tint)_55%,transparent)]')}>
                <button onClick={() => onSelectVehicle(v.id)} title={t.fleet.showOnMap(v.id)}
                  className="flex min-w-0 flex-1 flex-wrap items-center gap-x-2.5 gap-y-0.5 rounded-[10px] px-2.5 py-2 text-left focus-visible:outline-2 focus-visible:outline-amber">
                  <span className="h-3 w-[22px] shrink-0 rounded-[3px] shadow-[inset_0_0_0_1px_rgba(0,0,0,0.15)]" style={{ background: VEHICLE_COLOR[v.type] }} />
                  <span className="w-16 shrink-0 text-[14px] font-extrabold max-sm:flex-1">{v.id}</span>
                  <span className="min-w-0 flex-1 text-[13px] text-[var(--fm-park-text)] max-sm:order-1 max-sm:basis-full max-sm:pl-8 sm:truncate">
                    {[signalText(v), doing(v), v.trip?.destination].filter(Boolean).join(', ')}
                  </span>
                  <StatusChip status={st} />
                  {v.hours && <HoursLine h={v.hours} />}
                </button>
                <button onClick={() => onMessage(v.id)} aria-label={t.activity.messageTo(`${v.driver} (${v.id})`)} title={t.activity.messageTo(v.driver)}
                  className="mr-1 flex size-9 shrink-0 items-center justify-center rounded-[10px] text-muted-ink hover:bg-chip hover:text-ink focus-visible:outline-2 focus-visible:outline-amber">
                  <MessageSquare className="size-4" />
                </button>
              </li>
            )
          })}
        </ul>
      </Panel>

      <Panel aria-label={t.map.needsYou} className="flex min-h-0 flex-col gap-3 rounded-[18px] bg-[var(--fm-solid)] p-5">
        <div>
          <h1 className="text-[22px] font-extrabold">{t.map.needsYou}</h1>
          <p className="mt-1 text-[14px] text-muted-ink">
            {limit != null ? t.activity.limit(eur(limit), admin)
              : t.activity.noLimit}
          </p>
        </div>
        <div className="scroll-thin -mx-1 flex min-h-0 flex-col gap-3 px-1 pb-1 lg:overflow-y-auto">
          {approvals.length === 0 && others.length === 0 && (
            <p className="rounded-[14px] bg-chip p-4 text-[14px]"><b>{t.activity.clearTrucks}</b> <span className="text-muted-ink">{t.activity.clearText}</span></p>
          )}
          {approvals.map((a, i) => {
            const pick = a.options.find(o => o.id === a.recommended)
            return (
              <article key={a.id} className={cn('rounded-[14px] p-4', i === 0 ? 'bg-[var(--fm-solid)] shadow-[inset_0_0_0_2px_var(--fm-act)]' : 'bg-chip')}>
                <div className="flex justify-between gap-3">
                  <div className="text-[16px] font-extrabold">{tr(a.title)}</div>
                  <span className="text-[12px] whitespace-nowrap text-muted-ink">{hhmm(a.created)}</span>
                </div>
                <p className="mt-1.5 text-[14px] leading-[1.5] text-[var(--fm-park-text)]">{tr(a.summary)}</p>
                <p className={cn('mt-2 text-[13px] font-bold', a.can_decide ? 'text-good-text' : 'text-watch-text')}>
                  {a.can_decide ? (a.cost_eur != null ? t.activity.costWithin(eur(a.cost_eur)) : t.activity.within)
                    : a.blocked_reason ? tr(a.blocked_reason) : t.activity.sentTo(admin)}
                </p>
                <div className="mt-3 flex flex-wrap gap-2">
                  {a.can_decide && <Btn tone="primary" className="py-2 whitespace-normal" onClick={() => onReview(a)}>{pick ? tr(pick.label) : t.map.review}</Btn>}
                  <Btn tone="outline" onClick={() => onReview(a)}>{a.can_decide ? t.activity.otherOptions : t.map.view}</Btn>
                </div>
              </article>
            )
          })}
          {others.map(it => (
            <article key={it.key} className="flex items-start gap-3 rounded-[14px] bg-chip p-4">
              <span className="mt-1.5 size-2.5 shrink-0 rounded-full" style={{ background: it.tone === 'act' ? 'var(--fm-act)' : it.tone === 'watch' ? 'var(--fm-watch)' : 'var(--fm-amber)' }} />
              <div className="min-w-0 flex-1">
                <div className="text-[15px] font-extrabold">{it.title}</div>
                <p className="mt-0.5 text-[14px] text-[var(--fm-park-text)]">{it.detail}</p>
                <ProblemDetails it={it} />
                {it.sample && <div className="mt-1"><SampleTag /></div>}
              </div>
              {it.action && <Btn tone="outline" className="self-center bg-[var(--fm-solid)]" onClick={() => onAttention(it)}>{it.action.label}</Btn>}
            </article>
          ))}
        </div>
      </Panel>

      <Panel aria-label={t.activity.messages} className="flex min-h-0 flex-col gap-2.5 rounded-[18px] bg-[var(--fm-solid)] p-[18px]">
        <div className="flex items-baseline justify-between">
          <h2 className="text-[18px] font-extrabold">{t.activity.messages}</h2>
          <span className="text-[13px] text-muted-ink">{t.activity.yourTrucks}</span>
        </div>
        <p className="text-[12px] text-muted-ink">{t.activity.messagesHelp}</p>
        <ul className="scroll-thin flex min-h-0 flex-1 flex-col gap-2 lg:overflow-y-auto">
          {msgs.length === 0 && <li className="text-[13px] text-muted-ink">{t.activity.noMessages}</li>}
          {msgs.map(m => {
            const problem = m.text.includes('reported a problem')
            return (
              <li key={m.id} className={cn('rounded-[12px] p-3', problem ? 'bg-act-tint' : 'bg-chip')}>
                <div className="flex justify-between text-[13px]"><b>{problem ? t.activity.report : t.activity.youSent}</b><span className="text-muted-ink">{hhmm(m.t)}</span></div>
                <p className="mt-1 text-[14px]">{tr(m.text)}</p>
              </li>
            )
          })}
        </ul>
        <p className="text-[12px] text-muted-ink">{t.activity.messageHow}</p>
      </Panel>
    </div>
  )
}
