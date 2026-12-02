// AI activity (design/reference/ai-activity.reference.html): what the AI team decided by itself today.
// Undo calls POST /api/actions/{id}/undo, which really reverts the action in the backend and logs it.
// Things that can't be reversed (customer messages already sent) have no Undo.
// Learning from Undo: Undo asks why, and the reason is kept as company memory (the agents read it next
// time). The company admin can tick "Ask me first next time", which makes that kind of action an approval.
import { useCallback, useEffect, useMemo, useState } from 'react'
import { Redo2, Undo2 } from 'lucide-react'
import { Dialog, DialogContent, DialogDescription, DialogTitle } from '@/components/ui/dialog'
import { api } from '@/lib/api'
import { personOf, TEAM, hhmm } from '@/lib/fleet'
import type { AiAction, FleetState, LogEntry, MemoryItem } from '@/lib/types'
import { cn } from '@/lib/utils'
import { Badge, Btn, Panel } from '@/components/fm'
import { AutonomyPanel } from '@/components/Autonomy'

/** One-tap reasons per kind of action; "Other" is typed. */
const QUICK_REASONS: Record<string, string[]> = {
  assign: ['Wrong vehicle for this load', 'Driver needs rest', 'Customer asked for another truck', 'This order should wait'],
  reroute: ['The road is open again', 'The driver knows a faster way', 'Detour too long for this load'],
  service_trip: ['Vehicle is needed today', 'Service is already booked', 'Not due yet'],
  customer_notice: ['Customer already knew'],
}
const FALLBACK_REASONS = ['Not needed', 'Wrong decision', 'We handle this ourselves']
const SHORT_KIND: Record<string, string> = {
  assign: 'Assigning orders', reroute: 'Reroutes', service_trip: 'Service trips', customer_notice: 'Customer notices',
}

function simMinutes(clock: string) {
  const m = /Day (\d+) (\d\d):(\d\d)/.exec(clock)
  return m ? (Number(m[1]) - 1) * 1440 + Number(m[2]) * 60 + Number(m[3]) : 0
}

/** Agent log lines about the same vehicles within 20 minutes before the action: the "why". */
function related(a: AiAction, log: LogEntry[]) {
  const t = simMinutes(a.t)
  return log.filter(e => {
    const dt = t - simMinutes(e.t)
    return dt >= 0 && dt <= 20 && e.agent !== 'GTM Agent' && a.vehicles.some(v => e.text.includes(v))
  }).slice(-6)
}

function undoHint(a: AiAction, role: string) {
  if (!a.reversible) return 'Already done for real (for example a message that was sent), so it can’t be undone.'
  if (a.state === 'undone') return null
  if (a.can_undo) return null
  if (role === 'employee') return 'You can undo AI actions on your own trucks only.'
  if (role === 'guest') return 'Guests can look but not change anything.'
  if (role === 'superadmin') return 'Super admins support companies but never undo their decisions.'
  return 'Not allowed for your role.'
}

export function ActivityPage({ state, log, onUndo, onRedo, onSelectVehicle }: {
  state: FleetState
  log: LogEntry[]
  onUndo: (a: AiAction, reason: string, askFirst: boolean) => Promise<boolean>
  onRedo: (a: AiAction) => Promise<boolean>
  onSelectVehicle: (id: string) => void
}) {
  const actions = state.actions
  const [selId, setSelId] = useState<string | null>(null)
  const [busy, setBusy] = useState<string | null>(null)
  const [undoFor, setUndoFor] = useState<AiAction | null>(null)
  const [memory, setMemory] = useState<MemoryItem[]>([])
  const sel = actions.find(a => a.id === selId) ?? actions[0] ?? null
  const undone = actions.filter(a => a.state === 'undone').length
  const why = useMemo(() => (sel ? related(sel, log) : []), [sel, log])
  const k = state.kpi
  const isAdmin = state.me.role === 'logistics_admin'
  const askFirst = new Set(state.ask_first ?? [])
  const kinds = state.action_kinds ?? {}

  const loadMemory = useCallback(() => {
    api<{ memory: MemoryItem[] }>('/api/memory').then(d => setMemory(d.memory)).catch(() => { /* keep the last list */ })
  }, [])
  useEffect(() => { loadMemory(); const t = window.setInterval(loadMemory, 15000); return () => window.clearInterval(t) }, [loadMemory])

  const undo = (a: AiAction) => setUndoFor(a)
  async function confirmUndo(a: AiAction, reason: string, ask: boolean) {
    setBusy(a.id)
    try {
      const ok = await onUndo(a, reason, ask)
      if (ok) { setUndoFor(null); loadMemory() }
    } finally { setBusy(null) }
  }
  async function redo(a: AiAction) {
    setBusy(a.id)
    try { await onRedo(a) } finally { setBusy(null) }
  }
  async function toggleAskFirst(kind: string) {
    const next = askFirst.has(kind) ? [...askFirst].filter(x => x !== kind) : [...askFirst, kind]
    try { await api('/api/settings', { ask_first: next }) } catch { /* the toggle shows the server's state on the next poll */ }
  }

  const initial = (agent: string) => personOf(agent)[0]

  return (
    <div className="grid min-h-0 flex-1 gap-5 lg:grid-cols-[minmax(0,1fr)_420px] xl:grid-cols-[minmax(0,1fr)_460px]">
      <Panel aria-label="What the AI team did today" className="flex min-h-0 flex-col overflow-hidden rounded-[18px] bg-[var(--fm-solid)]">
        <div className="border-b border-line px-[22px] pt-5 pb-3.5">
          <h1 className="text-[24px] font-extrabold tracking-[-0.3px]">What your AI team did today</h1>
          <p className="mt-1.5 text-[14px] text-muted-ink">
            {k.auto_decisions} decisions made by itself
            {k.fuel_savings != null && k.fuel_savings > 0 ? `, €${Math.round(k.fuel_savings)} saved at cheaper stations` : ''}
            , {undone} undone by people. Small, low-risk changes only; anything bigger waits for you.
          </p>
          {Object.keys(kinds).length > 0 && (
            <div className="mt-3 flex flex-wrap items-center gap-1.5" role="group" aria-label="Ask me first">
              <span className="mr-1 text-[13px] font-bold">Ask me first:</span>
              {Object.keys(kinds).map(kind => {
                const on = askFirst.has(kind)
                return (
                  <button key={kind} disabled={!isAdmin} aria-pressed={on} onClick={() => toggleAskFirst(kind)}
                    title={isAdmin ? `${on ? 'Turn off' : 'Turn on'}: ${kinds[kind]} ${on ? 'happens automatically again' : 'waits for your approval'}`
                      : `${kinds[kind]}: ${on ? 'waits for approval' : 'automatic'}. Only ${state.me.admin_name} can change this.`}
                    className={cn('min-h-8 rounded-full border px-3 text-[13px] font-bold disabled:cursor-default',
                      on ? 'border-amber bg-amber-tint text-amber-text' : 'border-line text-muted-ink hover:enabled:bg-chip')}>
                    {SHORT_KIND[kind] ?? kinds[kind]}{on ? ' · asks first' : ''}
                  </button>
                )
              })}
            </div>
          )}
          <AutonomyPanel />
        </div>
        <ol className="scroll-thin min-h-0 flex-1 overflow-y-auto">
          {actions.length === 0 && (
            <li className="px-[22px] py-10 text-center text-muted-ink">
              Nothing yet today. When the AI team assigns, reroutes or books something by itself, it shows up here with an Undo.
            </li>
          )}
          {actions.map(a => {
            const u = a.state === 'undone'
            const on = sel?.id === a.id
            return (
              <li key={a.id}
                className={cn('grid grid-cols-[44px_minmax(0,1fr)_auto] items-center gap-3.5 border-b border-[color-mix(in_srgb,var(--fm-line)_50%,transparent)] px-[22px] py-3.5 transition-colors hover:bg-chip',
                  on && 'bg-[color-mix(in_srgb,var(--fm-amber-tint)_55%,transparent)] hover:bg-[color-mix(in_srgb,var(--fm-amber-tint)_70%,transparent)]')}>
                <div aria-hidden="true" className="flex size-10 items-center justify-center rounded-[12px] bg-chip text-[15px] font-extrabold">{initial(a.agent)}</div>
                <div className="min-w-0">
                  <div className={cn('text-[15px] font-bold', u && 'text-muted-ink line-through')}>{a.text}</div>
                  <div className="mt-0.5 text-[13px] text-muted-ink">{personOf(a.agent)}, {hhmm(a.t)}{a.vehicles.length ? ` · ${a.vehicles.join(', ')}` : ''}</div>
                  {u ? <div className="mt-1 text-[13px] font-bold text-muted-ink">Undone by {a.undone_by?.split(' (')[0] ?? 'you'}: {a.instead}{a.undo_reason ? ` Why: “${a.undo_reason}”` : ''}</div>
                    : !a.reversible && <div className="mt-1 text-[13px] font-bold text-[var(--fm-park-text)]">Already done, can’t be undone</div>}
                  {!u && a.redone && <div className="mt-1 text-[13px] font-bold text-good-text">Redone by {a.redone_by?.split(' (')[0] ?? 'you'}: {a.redone}</div>}
                  {u && a.redo_blocked && <div className="mt-1 text-[13px] font-bold text-watch-text">Can’t redo: {a.redo_blocked}</div>}
                </div>
                <div className="flex gap-2">
                  <Btn size="sm" className="min-h-10" onClick={() => setSelId(a.id)} aria-pressed={on}>Details</Btn>
                  {u && a.redoable && (
                    <Btn size="sm" tone="outline" className="min-h-10 bg-[var(--fm-solid)] font-extrabold" disabled={!a.can_redo || busy === a.id}
                      title={a.can_redo ? `Redo: put back “${a.text}” if still possible` : undoHint({ ...a, state: 'done', can_undo: false }, state.me.role) ?? ''}
                      onClick={() => redo(a)}>
                      {busy === a.id ? 'Redoing…' : 'Redo'}
                    </Btn>
                  )}
                  {a.reversible && !u && (
                    <Btn size="sm" tone="outline" className="min-h-10 bg-[var(--fm-solid)] font-extrabold" disabled={!a.can_undo || busy === a.id}
                      title={undoHint(a, state.me.role) ?? `Undo: ${a.text}`} onClick={() => undo(a)}>
                      {busy === a.id ? 'Undoing…' : 'Undo'}
                    </Btn>
                  )}
                </div>
              </li>
            )
          })}
        </ol>
      </Panel>

      <Panel aria-label="Decision details" className="flex min-h-0 flex-col gap-4 overflow-y-auto rounded-[18px] bg-[var(--fm-solid)] p-[22px] scroll-thin">
        {!sel ? <p className="text-muted-ink">Pick a decision to see why it was made.</p> : (
          <>
            <div className="flex items-center gap-3">
              <div className="flex size-11 shrink-0 items-center justify-center rounded-[14px] bg-amber-tint text-[18px] font-extrabold text-amber-text">{initial(sel.agent)}</div>
              <div className="min-w-0">
                <div className="text-[13px] font-bold text-muted-ink">
                  {personOf(sel.agent)} ({TEAM.find(t => t.agent === sel.agent)?.role ?? sel.agent}), {hhmm(sel.t)}
                </div>
                <h2 className={cn('text-[18px] font-extrabold', sel.state === 'undone' && 'text-muted-ink line-through')}>{sel.text}</h2>
              </div>
            </div>
            <div className="flex flex-wrap gap-1.5">
              {sel.state === 'undone' ? <Badge>Undone</Badge> : <Badge tone="good">Applied</Badge>}
              {sel.decided === 'approved' ? <Badge tone="amber">Approved by a person</Badge> : <Badge tone="neutral">Decided on its own</Badge>}
              {sel.reversible ? <Badge tone="neutral">Can be undone</Badge> : <Badge tone="neutral">Can’t be undone</Badge>}
              {sel.job && <Badge tone="neutral">Order {sel.job}</Badge>}
            </div>
            <section>
              <h3 className="mb-2 text-[14px] font-extrabold">Why</h3>
              {why.length ? (
                <ul className="flex flex-col gap-2">
                  {why.map(e => (
                    <li key={e.id} className="text-[14px] leading-[1.55] text-[var(--fm-park-text)]">
                      <b className="text-ink">{personOf(e.agent)}</b> <span className="text-[12px] text-muted-ink">{hhmm(e.t)}</span><br />{e.text}
                    </li>
                  ))}
                </ul>
              ) : <p className="text-[14px] leading-[1.55] text-muted-ink">The team’s notes from just before this decision are no longer in this browser’s log. Reports → AI decisions keeps them all.</p>}
            </section>
            {sel.vehicles.length > 0 && (
              <section>
                <h3 className="mb-2 text-[14px] font-extrabold">Vehicles</h3>
                <div className="flex flex-wrap gap-2">
                  {sel.vehicles.map(v => <Btn key={v} size="sm" onClick={() => onSelectVehicle(v)}>Show {v} on the map</Btn>)}
                </div>
              </section>
            )}
            {sel.state === 'undone' && (
              <p className="rounded-[12px] bg-chip p-3 text-[14px]"><b>Undone by {sel.undone_by}</b> at {sel.undone_at && hhmm(sel.undone_at)}. {sel.instead}
                {sel.undo_reason && <><br /><span className="text-muted-ink">Why:</span> {sel.undo_reason}</>}</p>
            )}
            {sel.state === 'done' && sel.redone && (
              <p className="rounded-[12px] bg-good-tint p-3 text-[14px] text-good-text"><b>Redone by {sel.redone_by}</b> at {sel.redone_at && hhmm(sel.redone_at)}. {sel.redone}</p>
            )}
            <section aria-label="What the team learned">
              <h3 className="mb-2 text-[14px] font-extrabold">What the team learned{memory.length ? ` (${memory.length})` : ''}</h3>
              {memory.length === 0 ? (
                <p className="text-[13px] leading-[1.5] text-muted-ink">When someone undoes a decision, FleetMind asks why and remembers it. The agents read these reasons before the same kind of decision next time.</p>
              ) : (
                <ul className="flex flex-col gap-2">
                  {memory.slice(0, 6).map(m => (
                    <li key={m.id} className="rounded-[12px] bg-chip p-3 text-[13px] leading-[1.5]">
                      <b className="text-[14px]">“{m.reason}”</b>
                      <div className="text-muted-ink">{m.by ?? 'Someone'} undid: {m.action}{m.ask_first ? ' · now asks first' : ''}</div>
                    </li>
                  ))}
                </ul>
              )}
            </section>
            <div className="flex-1" />
            {sel.reversible && sel.state === 'done' && (
              <div className="flex flex-col gap-2">
                <button disabled={!sel.can_undo || busy === sel.id} onClick={() => undo(sel)}
                  className="flex min-h-[46px] items-center justify-center gap-2 rounded-[12px] bg-ink text-[15px] font-extrabold text-[var(--fm-solid)] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-amber disabled:opacity-45">
                  <Undo2 className="size-4" />{busy === sel.id ? 'Undoing…' : 'Undo'}
                </button>
                {undoHint(sel, state.me.role) && <p className="text-[13px] text-muted-ink">{undoHint(sel, state.me.role)}</p>}
              </div>
            )}
            {sel.state === 'undone' && sel.redoable && (
              <div className="flex flex-col gap-2">
                <button disabled={!sel.can_redo || busy === sel.id} onClick={() => redo(sel)}
                  className="flex min-h-[46px] items-center justify-center gap-2 rounded-[12px] bg-ink text-[15px] font-extrabold text-[var(--fm-solid)] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-amber disabled:opacity-45">
                  <Redo2 className="size-4" />{busy === sel.id ? 'Redoing…' : 'Redo'}
                </button>
                <p className="text-[13px] text-muted-ink">
                  {sel.redo_blocked ? `Can’t redo: ${sel.redo_blocked}` : sel.can_redo ? 'Puts the action back if it is still possible; otherwise says why not.'
                    : undoHint({ ...sel, state: 'done', can_undo: false }, state.me.role)}
                </p>
              </div>
            )}
            {!sel.reversible && <p className="text-[13px] text-muted-ink">{undoHint(sel, state.me.role)}</p>}
          </>
        )}
      </Panel>
      {undoFor && <UndoDialog a={undoFor} isAdmin={isAdmin} adminName={state.me.admin_name} kinds={kinds}
        alreadyAsks={!!undoFor.kind && askFirst.has(undoFor.kind)} busy={busy === undoFor.id}
        onClose={() => setUndoFor(null)} onConfirm={(r, ask) => confirmUndo(undoFor, r, ask)} />}
    </div>
  )
}

function UndoDialog({ a, isAdmin, adminName, kinds, alreadyAsks, busy, onClose, onConfirm }: {
  a: AiAction
  isAdmin: boolean
  adminName: string
  kinds: Record<string, string>
  alreadyAsks: boolean
  busy: boolean
  onClose: () => void
  onConfirm: (reason: string, askFirst: boolean) => void
}) {
  const [reason, setReason] = useState('')
  const [ask, setAsk] = useState(false)
  const quick = (a.kind && QUICK_REASONS[a.kind]) || FALLBACK_REASONS
  const kindLabel = a.kind ? kinds[a.kind]?.toLowerCase() : null
  const ok = reason.trim().length >= 3
  return (
    <Dialog open onOpenChange={o => { if (!o) onClose() }}>
      <DialogContent className="glass max-w-[520px] rounded-[22px] border-0 p-6 text-ink sm:max-w-[520px]">
        <DialogTitle className="text-[20px] font-extrabold tracking-[-0.3px]">Undo this?</DialogTitle>
        <DialogDescription className="text-[14px] text-[var(--fm-park-text)]">{a.text}</DialogDescription>
        <form className="flex flex-col gap-3" onSubmit={e => { e.preventDefault(); if (ok) onConfirm(reason.trim(), ask) }}>
          <fieldset className="flex flex-col gap-2">
            <legend className="mb-1.5 text-[14px] font-extrabold">Why? The AI team remembers it next time.</legend>
            <div className="flex flex-wrap gap-1.5">
              {quick.map(q => (
                <button type="button" key={q} onClick={() => setReason(q)} aria-pressed={reason === q}
                  className={cn('min-h-9 rounded-full border px-3 text-[13px] font-bold',
                    reason === q ? 'border-ink bg-ink text-[var(--fm-solid)]' : 'border-line hover:bg-chip')}>{q}</button>
              ))}
            </div>
            <textarea value={reason} onChange={e => setReason(e.target.value)} rows={2} maxLength={300} aria-label="Reason"
              placeholder="Or say it in your own words" className="rounded-[12px] border border-line bg-chip p-2.5 text-[14px] outline-none focus-visible:border-amber" />
          </fieldset>
          {kindLabel && !alreadyAsks && (
            isAdmin ? (
              <label className="flex items-start gap-2.5 text-[14px]">
                <input type="checkbox" checked={ask} onChange={e => setAsk(e.target.checked)} className="mt-0.5 size-5 accent-[var(--fm-amber)]" />
                <span><b>Ask me first next time</b><br /><span className="text-muted-ink">{kinds[a.kind!]} will wait for approval instead of happening by itself. You can turn it off on this page.</span></span>
              </label>
            ) : <p className="text-[13px] text-muted-ink">Want the AI team to ask before {kindLabel}? {adminName} can turn on “Ask me first”.</p>
          )}
          {kindLabel && alreadyAsks && <p className="text-[13px] text-muted-ink">Ask me first is already on for {kindLabel}.</p>}
          <div className="flex gap-2">
            <Btn type="button" className="flex-1" onClick={onClose}>Keep it</Btn>
            <Btn tone="primary" type="submit" className="flex-1" disabled={!ok || busy}>{busy ? 'Undoing…' : 'Undo'}</Btn>
          </div>
        </form>
      </DialogContent>
    </Dialog>
  )
}
