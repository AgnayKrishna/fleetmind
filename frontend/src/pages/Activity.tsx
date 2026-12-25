// AI activity (design/reference/ai-activity.reference.html): what the AI team decided by itself today.
// Undo calls POST /api/actions/{id}/undo, which really reverts the action in the backend and logs it.
// Things that can't be reversed (customer messages already sent) have no Undo.
// Learning from Undo: Undo asks why, and the reason is kept as company memory (the agents read it next
// time). The company admin can tick "Ask me first next time", which makes that kind of action an approval.
import { useCallback, useEffect, useMemo, useState } from 'react'
import { Redo2, Undo2 } from 'lucide-react'
import { pick, t, tr } from '@/i18n'
import { Dialog, DialogContent, DialogDescription, DialogTitle } from '@/components/ui/dialog'
import { api } from '@/lib/api'
import { eur, personOf, hhmm } from '@/lib/fleet'
import type { AiAction, FleetState, LogEntry, MemoryItem } from '@/lib/types'
import { cn } from '@/lib/utils'
import { Badge, Btn, Panel } from '@/components/fm'
import { AutonomyPanel } from '@/components/Autonomy'

/** A kind of action by its short name, else the server's. */
const kindName = (kind: string, labels: Record<string, string>) => pick(t.common.kind, kind) ?? tr(labels[kind] ?? kind)

function simMinutes(clock: string) {
  const m = /Day (\d+) (\d\d):(\d\d)/.exec(clock)
  return m ? (Number(m[1]) - 1) * 1440 + Number(m[2]) * 60 + Number(m[3]) : 0
}

/** Agent log lines about the same vehicles within 20 minutes before the action: the "why". */
function related(a: AiAction, log: LogEntry[]) {
  const at = simMinutes(a.t)
  return log.filter(e => {
    const dt = at - simMinutes(e.t)
    return dt >= 0 && dt <= 20 && e.agent !== 'GTM Agent' && a.vehicles.some(v => e.text.includes(v))
  }).slice(-6)
}

function undoHint(a: AiAction, role: string) {
  if (!a.reversible) return t.activity.hint.notReversible
  if (a.state === 'undone') return null
  if (a.can_undo) return null
  if (role === 'employee') return t.activity.hint.employee
  if (role === 'guest') return t.activity.hint.guest
  if (role === 'superadmin') return t.activity.hint.superadmin
  return t.activity.hint.other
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
  useEffect(() => { loadMemory(); const timer = window.setInterval(loadMemory, 15000); return () => window.clearInterval(timer) }, [loadMemory])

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
    <div className="grid min-h-0 flex-1 grid-cols-[minmax(0,1fr)] gap-5 max-lg:auto-rows-min max-lg:overflow-y-auto lg:grid-cols-[minmax(0,1fr)_420px] xl:grid-cols-[minmax(0,1fr)_460px]">
      <Panel aria-label={t.activity.title} className="flex min-h-0 flex-col overflow-hidden rounded-[18px] bg-[var(--fm-solid)]">
        <div className="border-b border-line px-[22px] pt-5 pb-3.5">
          <h1 className="text-[24px] font-extrabold tracking-[-0.3px]">{t.activity.title}</h1>
          <p className="mt-1.5 text-[14px] text-muted-ink">
            {[t.activity.autoDecisions(k.auto_decisions), k.fuel_savings != null && k.fuel_savings > 0 && t.activity.savedFuel(eur(Math.round(k.fuel_savings))),
              t.activity.undoneByPeople(undone)].filter(Boolean).join(', ')}. {t.activity.smallOnly}
          </p>
          {Object.keys(kinds).length > 0 && (
            <div className="mt-3 flex flex-wrap items-center gap-1.5" role="group" aria-label={t.activity.askFirst}>
              <span className="mr-1 text-[13px] font-bold">{t.activity.askFirst}:</span>
              {Object.keys(kinds).map(kind => {
                const on = askFirst.has(kind)
                return (
                  <button key={kind} disabled={!isAdmin} aria-pressed={on} onClick={() => toggleAskFirst(kind)}
                    title={isAdmin ? (on ? t.activity.turnOff : t.activity.turnOn)(kindName(kind, kinds)) : t.activity.onlyAdmin(kindName(kind, kinds), on, state.me.admin_name)}
                    className={cn('min-h-8 rounded-full border px-3 text-[13px] font-bold disabled:cursor-default',
                      on ? 'border-amber bg-amber-tint text-amber-text' : 'border-line text-muted-ink hover:enabled:bg-chip')}>
                    {kindName(kind, kinds)}{on ? ` · ${t.activity.asksFirst}` : ''}
                  </button>
                )
              })}
            </div>
          )}
          <AutonomyPanel />
        </div>
        <ol className="scroll-thin min-h-0 flex-1 overflow-y-auto max-lg:max-h-[60vh]">
          {actions.length === 0 && (
            <li className="px-[22px] py-10 text-center text-muted-ink">
              {t.activity.empty}
            </li>
          )}
          {actions.map(a => {
            const u = a.state === 'undone'
            const on = sel?.id === a.id
            return (
              <li key={a.id}
                className={cn('grid grid-cols-[44px_minmax(0,1fr)_auto] items-center gap-3.5 border-b max-sm:grid-cols-[44px_minmax(0,1fr)] border-[color-mix(in_srgb,var(--fm-line)_50%,transparent)] px-[22px] py-3.5 transition-colors hover:bg-chip',
                  on && 'bg-[color-mix(in_srgb,var(--fm-amber-tint)_55%,transparent)] hover:bg-[color-mix(in_srgb,var(--fm-amber-tint)_70%,transparent)]')}>
                <div aria-hidden="true" className="flex size-10 items-center justify-center rounded-[12px] bg-chip text-[15px] font-extrabold">{initial(a.agent)}</div>
                <div className="min-w-0">
                  <div className={cn('text-[15px] font-bold', u && 'text-muted-ink line-through')}>{tr(a.text)}</div>
                  <div className="mt-0.5 text-[13px] text-muted-ink">{personOf(a.agent)}, {hhmm(a.t)}{a.vehicles.length ? ` · ${a.vehicles.join(', ')}` : ''}</div>
                  {u ? <div className="mt-1 text-[13px] font-bold text-muted-ink">{t.activity.undoneBy(a.undone_by?.split(' (')[0] ?? t.activity.someone)}: {tr(a.instead ?? '')}{a.undo_reason ? ` ${t.activity.why}: “${a.undo_reason}”` : ''}</div>
                    : !a.reversible && <div className="mt-1 text-[13px] font-bold text-[var(--fm-park-text)]">{t.activity.alreadyDone}</div>}
                  {!u && a.redone && <div className="mt-1 text-[13px] font-bold text-good-text">{t.activity.redoneBy(a.redone_by?.split(' (')[0] ?? t.activity.someone)}: {tr(a.redone)}</div>}
                  {u && a.redo_blocked && <div className="mt-1 text-[13px] font-bold text-watch-text">{t.activity.cantRedo(tr(a.redo_blocked))}</div>}
                </div>
                <div className="flex flex-wrap gap-2 max-sm:col-start-2">
                  <Btn size="sm" className="min-h-10" onClick={() => setSelId(a.id)} aria-pressed={on}>{t.activity.details}</Btn>
                  {u && a.redoable && (
                    <Btn size="sm" tone="outline" className="min-h-10 bg-[var(--fm-solid)] font-extrabold" disabled={!a.can_redo || busy === a.id}
                      title={a.can_redo ? t.activity.redoTitle(tr(a.text)) : undoHint({ ...a, state: 'done', can_undo: false }, state.me.role) ?? ''}
                      onClick={() => redo(a)}>
                      {busy === a.id ? t.activity.redoing : t.activity.redo}
                    </Btn>
                  )}
                  {a.reversible && !u && (
                    <Btn size="sm" tone="outline" className="min-h-10 bg-[var(--fm-solid)] font-extrabold" disabled={!a.can_undo || busy === a.id}
                      title={undoHint(a, state.me.role) ?? t.activity.undoTitle(tr(a.text))} onClick={() => undo(a)}>
                      {busy === a.id ? t.activity.undoing : t.common.undo}
                    </Btn>
                  )}
                </div>
              </li>
            )
          })}
        </ol>
      </Panel>

      <Panel aria-label={t.activity.decision} className="flex min-h-0 flex-col gap-4 rounded-[18px] lg:overflow-y-auto bg-[var(--fm-solid)] p-[22px] scroll-thin">
        {!sel ? <p className="text-muted-ink">{t.activity.pick}</p> : (
          <>
            <div className="flex items-center gap-3">
              <div className="flex size-11 shrink-0 items-center justify-center rounded-[14px] bg-amber-tint text-[18px] font-extrabold text-amber-text">{initial(sel.agent)}</div>
              <div className="min-w-0">
                <div className="text-[13px] font-bold text-muted-ink">
                  {personOf(sel.agent)} ({pick(t.common.team, sel.agent) ?? sel.agent}), {hhmm(sel.t)}
                </div>
                <h2 className={cn('text-[18px] font-extrabold', sel.state === 'undone' && 'text-muted-ink line-through')}>{tr(sel.text)}</h2>
              </div>
            </div>
            <div className="flex flex-wrap gap-1.5">
              {sel.state === 'undone' ? <Badge>{t.activity.undone}</Badge> : <Badge tone="good">{t.activity.applied}</Badge>}
              {sel.decided === 'approved' ? <Badge tone="amber">{t.activity.byPerson}</Badge> : <Badge tone="neutral">{t.activity.byItself}</Badge>}
              {sel.reversible ? <Badge tone="neutral">{t.activity.canUndo}</Badge> : <Badge tone="neutral">{t.activity.cantUndo}</Badge>}
              {sel.job && <Badge tone="neutral">{t.activity.order(sel.job)}</Badge>}
            </div>
            <section>
              <h3 className="mb-2 text-[14px] font-extrabold">{t.activity.why}</h3>
              {why.length ? (
                <ul className="flex flex-col gap-2">
                  {why.map(e => (
                    <li key={e.id} className="text-[14px] leading-[1.55] text-[var(--fm-park-text)]">
                      <b className="text-ink">{personOf(e.agent)}</b> <span className="text-[12px] text-muted-ink">{hhmm(e.t)}</span><br />{tr(e.text)}
                    </li>
                  ))}
                </ul>
              ) : <p className="text-[14px] leading-[1.55] text-muted-ink">{t.activity.noNotes}</p>}
            </section>
            {sel.vehicles.length > 0 && (
              <section>
                <h3 className="mb-2 text-[14px] font-extrabold">{t.activity.vehicles}</h3>
                <div className="flex flex-wrap gap-2">
                  {sel.vehicles.map(v => <Btn key={v} size="sm" onClick={() => onSelectVehicle(v)}>{t.fleet.showOnMap(v)}</Btn>)}
                </div>
              </section>
            )}
            {sel.state === 'undone' && (
              <p className="rounded-[12px] bg-chip p-3 text-[14px]"><b>{t.activity.undoneBy(sel.undone_by ?? t.activity.someone)}</b> {sel.undone_at && t.activity.atTime(hhmm(sel.undone_at))}. {tr(sel.instead ?? '')}
                {sel.undo_reason && <><br /><span className="text-muted-ink">{t.activity.why}:</span> {sel.undo_reason}</>}</p>
            )}
            {sel.state === 'done' && sel.redone && (
              <p className="rounded-[12px] bg-good-tint p-3 text-[14px] text-good-text"><b>{t.activity.redoneBy(sel.redone_by ?? t.activity.someone)}</b> {sel.redone_at && t.activity.atTime(hhmm(sel.redone_at))}. {tr(sel.redone)}</p>
            )}
            <section aria-label={t.activity.learned}>
              <h3 className="mb-2 text-[14px] font-extrabold">{t.activity.learned}{memory.length ? ` (${memory.length})` : ''}</h3>
              {memory.length === 0 ? (
                <p className="text-[13px] leading-[1.5] text-muted-ink">{t.activity.learnedHelp}</p>
              ) : (
                <ul className="flex flex-col gap-2">
                  {memory.slice(0, 6).map(m => (
                    <li key={m.id} className="rounded-[12px] bg-chip p-3 text-[13px] leading-[1.5]">
                      <b className="text-[14px]">“{m.reason}”</b>
                      <div className="text-muted-ink">{t.activity.undid(m.by ?? t.activity.somebody, tr(m.action))}{m.ask_first ? ` · ${t.activity.nowAsks}` : ''}</div>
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
                  <Undo2 className="size-4" />{busy === sel.id ? t.activity.undoing : t.common.undo}
                </button>
                {undoHint(sel, state.me.role) && <p className="text-[13px] text-muted-ink">{undoHint(sel, state.me.role)}</p>}
              </div>
            )}
            {sel.state === 'undone' && sel.redoable && (
              <div className="flex flex-col gap-2">
                <button disabled={!sel.can_redo || busy === sel.id} onClick={() => redo(sel)}
                  className="flex min-h-[46px] items-center justify-center gap-2 rounded-[12px] bg-ink text-[15px] font-extrabold text-[var(--fm-solid)] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-amber disabled:opacity-45">
                  <Redo2 className="size-4" />{busy === sel.id ? t.activity.redoing : t.activity.redo}
                </button>
                <p className="text-[13px] text-muted-ink">
                  {sel.redo_blocked ? t.activity.cantRedo(tr(sel.redo_blocked)) : sel.can_redo ? t.activity.redoHelp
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
  const quick = pick<string[]>(t.activity.reasons, a.kind) ?? t.activity.reasons.other
  const kindLabel = a.kind && kinds[a.kind] ? kindName(a.kind, kinds) : null
  const ok = reason.trim().length >= 3
  return (
    <Dialog open onOpenChange={o => { if (!o) onClose() }}>
      <DialogContent className="glass max-w-[520px] rounded-[22px] border-0 p-6 text-ink sm:max-w-[520px]">
        <DialogTitle className="text-[20px] font-extrabold tracking-[-0.3px]">{t.activity.undoThis}</DialogTitle>
        <DialogDescription className="text-[14px] text-[var(--fm-park-text)]">{tr(a.text)}</DialogDescription>
        <form className="flex flex-col gap-3" onSubmit={e => { e.preventDefault(); if (ok) onConfirm(reason.trim(), ask) }}>
          <fieldset className="flex flex-col gap-2">
            <legend className="mb-1.5 text-[14px] font-extrabold">{t.activity.whyAsk}</legend>
            <div className="flex flex-wrap gap-1.5">
              {quick.map(q => (
                <button type="button" key={q} onClick={() => setReason(q)} aria-pressed={reason === q}
                  className={cn('min-h-9 rounded-full border px-3 text-[13px] font-bold',
                    reason === q ? 'border-ink bg-ink text-[var(--fm-solid)]' : 'border-line hover:bg-chip')}>{q}</button>
              ))}
            </div>
            <textarea value={reason} onChange={e => setReason(e.target.value)} rows={2} maxLength={300} aria-label={t.activity.reason}
              placeholder={t.activity.ownWords} className="rounded-[12px] border border-line bg-chip p-2.5 text-[14px] outline-none focus-visible:border-amber" />
          </fieldset>
          {kindLabel && !alreadyAsks && (
            isAdmin ? (
              <label className="flex items-start gap-2.5 text-[14px]">
                <input type="checkbox" checked={ask} onChange={e => setAsk(e.target.checked)} className="mt-0.5 size-5 accent-[var(--fm-amber)]" />
                <span><b>{t.activity.askNext}</b><br /><span className="text-muted-ink">{t.activity.askNextHelp(kindLabel)}</span></span>
              </label>
            ) : <p className="text-[13px] text-muted-ink">{t.activity.wantAsk(kindLabel, adminName)}</p>
          )}
          {kindLabel && alreadyAsks && <p className="text-[13px] text-muted-ink">{t.activity.alreadyAsks(kindLabel)}</p>}
          <div className="flex gap-2">
            <Btn type="button" className="flex-1" onClick={onClose}>{t.activity.keep}</Btn>
            <Btn tone="primary" type="submit" className="flex-1" disabled={!ok || busy}>{busy ? t.activity.undoing : t.common.undo}</Btn>
          </div>
        </form>
      </DialogContent>
    </Dialog>
  )
}
