// Demo tour: a guided 5-minute walk through FleetMind for a professor or a carrier meeting. Each step moves
// the app (page, vehicle, dialogs) and gives the presenter one line to say. Sample data is tagged as such.
import { useEffect, useRef, useState } from 'react'
import { ChevronLeft, ChevronRight, X } from 'lucide-react'
import { t, tr } from '@/i18n'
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

/** The title and what to say are in t.tour[key]. */
interface Step {
  key: 'live' | 'person' | 'hours' | 'money' | 'email' | 'breakdown' | 'undo' | 'real'
  body: (c: TourCtx) => string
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
    key: 'live',
    body: () => t.tour.live.body,
    enter: c => { c.setPage('map'); c.selectVehicle(null) },
  },
  {
    key: 'person',
    body: () => t.tour.person.body,
    enter: c => { c.setPage('map'); c.selectVehicle(null) },
  },
  {
    key: 'hours',
    body: c => {
      const v = hoursVehicle(c.state)
      const h = t.tour.hours, state = v?.hours.warning ? tr(v.hours.warning.text) : t.tour.withinLimits
      return [h.body, v && `${h.shown(v.id, v.driver, state).replace(/\.$/, '')}.`, h.never].filter(Boolean).join(' ')
    },
    enter: c => { c.setPage('map'); const v = hoursVehicle(c.state); if (v) c.selectVehicle(v.id) },
  },
  {
    key: 'money',
    body: c => {
      const seesPrices = c.state.me.role === 'logistics_admin'
      const sample = c.state.jobs.some(j => j.sample && j.status !== 'delivered')
      const m = t.tour.money
      return seesPrices ? `${m.body} ${sample ? m.sample : m.noSample} ${m.quote}` : m.noPrices
    },
    enter: c => { c.selectVehicle(null); c.setPage('orders') },
  },
  {
    key: 'email',
    body: c => (c.canWrite ? t.tour.email.body : t.tour.email.look),
    enter: c => { c.setPage('orders'); if (c.canWrite) c.openPaste(SAMPLE_EMAIL) },
  },
  {
    key: 'breakdown',
    body: c => {
      const v = loadedTruck(c.state)
      return `${v ? t.tour.breakdown.one(v.id) : t.tour.breakdown.any}, ${t.tour.breakdown.body}`
    },
    enter: c => { c.setPage('map'); const v = loadedTruck(c.state); c.selectVehicle(v?.id ?? null); c.openWhatIf({ kind: 'breakdown', vehicle: v?.id }) },
  },
  {
    key: 'undo',
    body: () => t.tour.undo.body,
    enter: c => { c.selectVehicle(null); c.setPage('activity') },
  },
  {
    key: 'real',
    body: () => t.tour.real.body,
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
    const timer = window.setInterval(() => setElapsed(Math.floor((Date.now() - t0.current) / 1000)), 1000)
    return () => window.clearInterval(timer)
  }, [])
  useEffect(() => {
    const key = (e: KeyboardEvent) => { if (e.key === 'Escape' && e.shiftKey) onEnd() }
    window.addEventListener('keydown', key)
    return () => window.removeEventListener('keydown', key)
  }, [onEnd])

  const target = (TOUR_MINUTES * 60 * (i + 1)) / STEPS.length
  const mmss = (s: number) => `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`
  return (
    <aside aria-label={t.tour.label} aria-live="polite"
      className="pointer-events-auto fixed right-4 bottom-4 z-[60] flex w-[380px] max-w-[calc(100vw-2rem)] flex-col gap-2.5 rounded-[18px] bg-[var(--fm-solid)] p-4 text-ink shadow-[0_8px_30px_rgba(24,25,28,.22)] ring-2 ring-amber">
      <div className="flex items-center gap-2">
        <span className="rounded-full bg-amber-tint px-2.5 py-0.5 text-[12px] font-extrabold text-amber-text">{t.tour.step(i + 1, STEPS.length)}</span>
        <SampleTag />
        <span className={cn('ml-auto text-[12px] font-bold tabular-nums', elapsed > target + 20 ? 'text-watch-text' : 'text-muted-ink')}
          title={t.tour.total(TOUR_MINUTES)}>{mmss(elapsed)} / {TOUR_MINUTES}:00</span>
        <button onClick={onEnd} aria-label={t.tour.end} className="flex size-8 items-center justify-center rounded-[10px] text-muted-ink hover:bg-chip"><X className="size-4" /></button>
      </div>
      <div className="h-1 overflow-hidden rounded bg-chip" aria-hidden="true">
        <div className="h-1 bg-amber transition-[width] duration-300" style={{ width: `${((i + 1) / STEPS.length) * 100}%` }} />
      </div>
      <h2 className="text-[18px] leading-tight font-extrabold">{t.tour[step.key].title}</h2>
      <p className="text-[14px] leading-[1.5] text-[var(--fm-park-text)]">{step.body(ctx)}</p>
      <p className="rounded-[10px] bg-chip px-3 py-2 text-[13px] italic">{t.tour.say} {t.tour[step.key].say}</p>
      <div className="flex gap-2">
        <Btn size="sm" disabled={i === 0} onClick={() => setI(i - 1)}><ChevronLeft className="size-4" />{t.common.back}</Btn>
        {i < STEPS.length - 1
          ? <Btn size="sm" tone="primary" className="flex-1" onClick={() => setI(i + 1)}>{t.tour.next}<ChevronRight className="size-4" /></Btn>
          : <Btn size="sm" tone="primary" className="flex-1" onClick={onEnd}>{t.tour.end}</Btn>}
      </div>
    </aside>
  )
}

export const TOUR_STEPS = STEPS.length
