// Demo tour: a guided 5-minute walk through FleetMind for a professor or a carrier meeting. Each step moves
// the app (page, vehicle, dialogs) and gives the presenter one line to say. Sample data is tagged as such.
import { useEffect, useRef, useState } from 'react'
import { ChevronLeft, ChevronRight, X } from 'lucide-react'
import type { Page } from './TopBar'
import type { WhatIfStart } from './WhatIf'
import type { FleetState, Vehicle } from '@/lib/types'
import { cn } from '@/lib/utils'
import { Btn, SampleTag } from './fm'

export const TOUR_MINUTES = 5

/** Sample customer email for the "order from an email" step (made up). */
export const SAMPLE_EMAIL = `From: Anna Berzina <anna@sample-baltic-wood.lv>
Subject: Transport tomorrow

Hello! We need 9 t of timber picked up at the Freeport of Riga and delivered to Valmiera by 15:30. It's urgent.

Best regards,
Anna Berzina
SIA Baltic Wood (sample)`

export interface TourCtx {
  state: FleetState
  canWrite: boolean
  setPage: (p: Page) => void
  selectVehicle: (id: string | null) => void
  openWhatIf: (s: WhatIfStart) => void
  openPaste: (text: string) => void
}

interface Step {
  title: string
  body: (c: TourCtx) => string
  say: string
  enter: (c: TourCtx) => void
}

const LEVEL = { over: 0, now: 1, soon: 2, ok: 3 }
function hoursVehicle(s: FleetState): Vehicle | undefined {
  return [...s.vehicles].filter(v => v.hours).sort((a, b) => LEVEL[a.hours.level] - LEVEL[b.hours.level]
    || a.hours.drive_left_week_min - b.hours.drive_left_week_min)[0]
}
function loadedTruck(s: FleetState): Vehicle | undefined {
  return s.vehicles.find(v => v.status === 'to_dropoff' && v.job_id) ?? s.vehicles.find(v => v.job_id)
}

const STEPS: Step[] = [
  {
    title: 'A live fleet with an AI team',
    body: () => '30 trucks and vans driving in Latvia, simulated minute by minute. A team of AI agents dispatches, reroutes and plans fuel and service; people decide what matters.',
    say: '“This is the control centre. Everything you see moves live.”',
    enter: c => { c.setPage('map'); c.selectVehicle(null) },
  },
  {
    title: 'Only what needs a person',
    body: () => 'Needs you, on the left, lists only decisions for a person, each with one button. Small, low-risk changes are applied by the AI team and logged, so nobody has to watch every truck.',
    say: '“The manager sees exceptions, not the whole fleet.”',
    enter: c => { c.setPage('map'); c.selectVehicle(null) },
  },
  {
    title: 'Driving-time co-pilot',
    body: c => {
      const v = hoursVehicle(c.state)
      return `EU rules 561/2006: a break after 4 h 30 of driving, 9 h a day (10 h twice a week), 56 h a week, 90 h in two weeks, daily and weekly rest. ${v ? `${v.id} (${v.driver}) is shown: ${v.hours.warning?.text ?? 'within all limits'}` : ''} Dispatch never plans past these limits.`
    },
    say: '“FleetMind warns before a driver runs out of hours, not after.”',
    enter: c => { c.setPage('map'); const v = hoursVehicle(c.state); if (v) c.selectVehicle(v.id) },
  },
  {
    title: 'Orders, and which ones lose money',
    body: c => {
      const seesPrices = c.state.me.role === 'logistics_admin'
      const sample = c.state.jobs.some(j => j.sample && j.status !== 'delivered')
      if (!seesPrices) return 'Prices and margins are for the company admin only; dispatchers and guests see the orders, not the money. The admin view checks each order’s price against its cost and marks the ones that lose money.'
      return 'The company admin sees each order’s price against its cost: fuel, driver time and tolls. '
        + (sample ? 'The Baltic Wood order (sample) is priced below its cost, so it is marked “This order loses money”. '
          : 'Orders priced below their cost are marked “This order loses money”. ')
        + 'Quote gives a price that keeps the margin.'
    },
    say: '“Every order is checked against what it really costs us.”',
    enter: c => { c.selectVehicle(null); c.setPage('orders') },
  },
  {
    title: 'An order from an email',
    body: c => c.canWrite
      ? 'A customer email (sample) is pasted in. Simple rules, no paid AI, read the places, weight, cargo, deadline and customer in English, Latvian or Russian. Nothing is created until a person presses Create order.'
      : 'Paste a customer email in English, Latvian or Russian and FleetMind fills in a draft order. Nothing is created until a person checks it. (Guests can look, so the dialog stays closed here.)',
    say: '“From a customer’s email to a checked order in seconds.”',
    enter: c => { c.setPage('orders'); if (c.canWrite) c.openPaste(SAMPLE_EMAIL) },
  },
  {
    title: 'What if a truck breaks down?',
    body: c => {
      const v = loadedTruck(c.state)
      return `${v ? `${v.id} breaks down` : 'A truck breaks down'}, tried on a copy of today: which deliveries become late and what it costs (repair, towing, late penalties). Nothing real changes.`
    },
    say: '“We can test a bad day before it happens.”',
    enter: c => { c.setPage('map'); const v = loadedTruck(c.state); c.selectVehicle(v?.id ?? null); c.openWhatIf({ kind: 'breakdown', vehicle: v?.id }) },
  },
  {
    title: 'Undo teaches the team',
    body: () => 'Everything the AI team did by itself is listed with an Undo. FleetMind asks why and remembers it; the agents read those reasons next time. “Ask me first” turns that kind of decision into an approval.',
    say: '“People stay in charge, and the system learns from them.”',
    enter: c => { c.selectVehicle(null); c.setPage('activity') },
  },
  {
    title: 'What is real and what is sample',
    body: () => 'Real: the routing services, the EU driving-time rules, the decision rules and the safety checks. Sample: the fleet and its movements, customers, prices and the fuel stations. Connecting real trackers and orders is the next step.',
    say: '“Questions?”',
    enter: c => { c.selectVehicle(null); c.setPage('map') },
  },
]

export function Tour({ ctx, onEnd }: { ctx: TourCtx; onEnd: () => void }) {
  const [i, setI] = useState(0)
  const [elapsed, setElapsed] = useState(0)
  const t0 = useRef(Date.now())
  const latest = useRef(ctx)
  latest.current = ctx
  const step = STEPS[i]

  useEffect(() => { STEPS[i].enter(latest.current) }, [i])
  useEffect(() => {
    const t = window.setInterval(() => setElapsed(Math.floor((Date.now() - t0.current) / 1000)), 1000)
    return () => window.clearInterval(t)
  }, [])
  useEffect(() => {
    const key = (e: KeyboardEvent) => { if (e.key === 'Escape' && e.shiftKey) onEnd() }
    window.addEventListener('keydown', key)
    return () => window.removeEventListener('keydown', key)
  }, [onEnd])

  const target = (TOUR_MINUTES * 60 * (i + 1)) / STEPS.length
  const mmss = (s: number) => `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`
  return (
    <aside aria-label="Demo tour" aria-live="polite"
      className="pointer-events-auto fixed right-4 bottom-4 z-[60] flex w-[380px] max-w-[calc(100vw-2rem)] flex-col gap-2.5 rounded-[18px] bg-[var(--fm-solid)] p-4 text-ink shadow-[0_8px_30px_rgba(24,25,28,.22)] ring-2 ring-amber">
      <div className="flex items-center gap-2">
        <span className="rounded-full bg-amber-tint px-2.5 py-0.5 text-[12px] font-extrabold text-amber-text">Demo tour · {i + 1} of {STEPS.length}</span>
        <SampleTag />
        <span className={cn('ml-auto text-[12px] font-bold tabular-nums', elapsed > target + 20 ? 'text-watch-text' : 'text-muted-ink')}
          title={`About ${TOUR_MINUTES} minutes in total`}>{mmss(elapsed)} / {TOUR_MINUTES}:00</span>
        <button onClick={onEnd} aria-label="End the tour" className="flex size-8 items-center justify-center rounded-[10px] text-muted-ink hover:bg-chip"><X className="size-4" /></button>
      </div>
      <div className="h-1 overflow-hidden rounded bg-chip" aria-hidden="true">
        <div className="h-1 bg-amber transition-[width] duration-300" style={{ width: `${((i + 1) / STEPS.length) * 100}%` }} />
      </div>
      <h2 className="text-[18px] leading-tight font-extrabold">{step.title}</h2>
      <p className="text-[14px] leading-[1.5] text-[var(--fm-park-text)]">{step.body(ctx)}</p>
      <p className="rounded-[10px] bg-chip px-3 py-2 text-[13px] italic">Say: {step.say}</p>
      <div className="flex gap-2">
        <Btn size="sm" disabled={i === 0} onClick={() => setI(i - 1)}><ChevronLeft className="size-4" />Back</Btn>
        {i < STEPS.length - 1
          ? <Btn size="sm" tone="primary" className="flex-1" onClick={() => setI(i + 1)}>Next<ChevronRight className="size-4" /></Btn>
          : <Btn size="sm" tone="primary" className="flex-1" onClick={onEnd}>End the tour</Btn>}
      </div>
    </aside>
  )
}

export const TOUR_STEPS = STEPS.length
