// While a new company isn't set up: a line for its admin on every page, a message instead of an empty map, and in Settings
// the way back into the setup. state.setup is null for a simulation, so the demo company never shows any of this.
import { ArrowRight } from 'lucide-react'
import { t } from '@/i18n'
import type { FleetState } from '@/lib/types'
import { cn } from '@/lib/utils'
import { Btn, Panel } from './fm'
import { UndoReplace } from './UndoReplace'

const open = () => { location.hash = '#/setup' }

export function SetupBanner() {
  return (
    <div role="status" className="pointer-events-auto flex flex-wrap items-center gap-x-3 gap-y-1 rounded-[16px] bg-amber-tint px-4 py-1.5 text-[14px] font-bold text-amber-text shadow-[var(--fm-shadow)]">
      <span className="flex-1">{t.setup.banner}</span>
      <button onClick={open} className="flex min-h-11 items-center gap-1.5 rounded-[10px] px-2 font-extrabold underline focus-visible:outline-2 focus-visible:outline-amber">
        {t.setup.go}<ArrowRight className="size-4" aria-hidden="true" /></button>
    </div>
  )
}

/** Instead of an empty map. admin: can do something about it; everybody else hears who does. */
export function SetupWaiting({ state, admin, className }: { state: FleetState; admin: boolean; className?: string }) {
  const m = t.setup, name = state.me.admin_name
  const Title = admin ? 'h2' : 'h1'               // for the others this is the whole page
  return (
    <Panel role="status" className={cn('flex w-[420px] max-w-[calc(100%-24px)] flex-col gap-3 bg-[var(--fm-solid)] p-6', className)}>
      <Title className="text-[20px] font-extrabold">{admin ? m.emptyTitle : m.waitingTitle}</Title>
      <p className="text-[15px] leading-[1.5] text-[var(--fm-park-text)]">{admin ? m.emptyText : name ? m.waiting(name) : m.waitingAnyone}</p>
      {admin && <Btn tone="primary" size="lg" onClick={open}>{m.go}</Btn>}
    </Panel>
  )
}

/** Settings: open the setup again (live companies), and the undo for "Replace the sample fleet". */
export function SetupCard({ state }: { state: FleetState }) {
  const m = t.setup
  return (
    <div className="flex flex-col gap-5 empty:hidden lg:col-span-2">
      {state.setup && (
        <Panel aria-label={m.again} className="flex flex-wrap items-center gap-3 rounded-[18px] bg-[var(--fm-solid)] p-5">
          <div className="min-w-[200px] flex-1">
            <h2 className="text-[18px] font-extrabold">{m.again}</h2>
            <p className="mt-0.5 text-[13px] text-muted-ink">{state.setup.finished ? m.againHelp : m.banner}</p>
          </div>
          <Btn tone="outline" onClick={open}>{state.setup.finished ? m.open : m.go}</Btn>
        </Panel>
      )}
      <UndoReplace />
    </div>
  )
}
