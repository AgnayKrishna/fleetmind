import { motion, useReducedMotion } from 'motion/react'
import { X } from 'lucide-react'
import { doing, dueService, hmin, signalText, statusOf } from '@/lib/fleet'
import type { Approval, RouteSource, Vehicle } from '@/lib/types'
import { cn } from '@/lib/utils'
import { Badge, Btn, Panel, SampleTag, StatusChip } from './fm'
import { VehicleGlyph } from './VehicleSymbols'

const ROUTE_LABEL: Record<RouteSource, string> = {
  tomtom: 'TomTom, live traffic', here: 'HERE, live traffic', osrm: 'OpenStreetMap roads (no traffic)',
  fallback: 'straight-line estimate',
}

/** Bolt-style bottom sheet for the selected vehicle, with one full-width amber primary action. */
export function VehicleSheet({ v, approval, canWrite, compact, onClose, onMessage, onEnergy, onBackInUse, onService, onReview, onWhatIf, className }: {
  v: Vehicle
  approval: Approval | null          // a pending decision about this vehicle
  canWrite: boolean
  compact: boolean
  onClose: () => void
  onMessage: () => void
  onEnergy: () => Promise<void>
  onBackInUse: () => Promise<void>   // live: a person says that the repair or the service is over
  onService: () => void              // its service reminders
  onReview: (a: Approval) => void
  onWhatIf?: () => void              // "What if it breaks down?" (runs on a copy, changes nothing)
  className?: string
}) {
  const reduce = useReducedMotion() || compact     // lite mode: no sliding
  const t = v.trip
  const first = v.driver.split(' ')[0]
  const energyBtn = canWrite && v.mine && v.energy_stop
  const st = v.energy_stop
  const due = dueService(v)
  let primary: { label: string; run: () => void } | null = null
  if (approval && approval.can_decide) primary = { label: `Review: ${approval.title}`, run: () => onReview(approval) }
  else if (energyBtn && st) primary = { label: v.unit === 'kWh' ? `Charge at ${st.name} · ${st.minutes} min` : `Refuel at ${st.name} · €${st.price_eur_l?.toFixed(2)}/L`, run: () => { onEnergy() } }
  else if (canWrite) primary = { label: `Message ${first}`, run: onMessage }

  return (
    <motion.div initial={reduce ? false : { y: 40, opacity: 0 }} animate={{ y: 0, opacity: 1 }} exit={reduce ? { opacity: 0 } : { y: 40, opacity: 0 }}
      transition={{ type: 'spring', stiffness: 380, damping: 34 }} className={className}>
      <Panel aria-label={`Selected vehicle ${v.id}`}
        className={cn('flex flex-col', compact ? 'gap-2.5 rounded-[16px] px-4 py-3.5' : 'gap-3.5 rounded-[26px] px-[22px] pt-3 pb-5')}>
        {!compact && <div className="mx-auto h-[5px] w-10 rounded-full bg-[var(--fm-line)]" aria-hidden="true" />}
        <div className="flex flex-wrap items-center gap-[18px]">
          {!compact && <VehicleGlyph v={v} size="lg" />}
          <div className="min-w-[220px] flex-1">
            <div className="flex flex-wrap items-center gap-2.5">
              <span className={cn('font-extrabold', compact ? 'text-[16px]' : 'text-[22px] tracking-[-0.4px]')}>{v.id}{compact && ` · ${v.driver}`}</span>
              <StatusChip status={statusOf(v)} label={statusOf(v) === 'nosignal' ? signalText(v) : null} />
              {!v.gps ? <Badge>Simulation</Badge> : v.gps.state === 'ok' && (
                <Badge tone="good" title={`Last position ${v.gps.since}`}>Live GPS{v.gps.source ? ` · ${v.gps.source}` : ''}</Badge>)}
              {t?.cargo && !t.counted_from && (t.on_time ? <Badge tone="good">Arrives on time</Badge> : <Badge tone="watch">Late by {t.late_min} min</Badge>)}
              {t?.priority === 'urgent' && <Badge tone="act">Urgent</Badge>}
            </div>
            <div className={cn('mt-1 text-muted-ink', compact ? 'text-[13px]' : 'text-[14px]')}>
              {!compact && `${v.driver} · `}{v.label} · {doing(v)}
              {t ? ` · ${t.remaining_km} km to ${t.destination}` : ''}
              {v.hours ? ` · ${hmin(v.hours.drive_left_today_min)} driving left today, ${hmin(v.hours.drive_left_week_min)} this week`
                : ` · ${Math.max(0, 9 - v.drive_today_h).toFixed(1)} h driving left today`}
            </div>
            {v.gps && (v.gps.state !== 'ok' ? (
              <div className="mt-1 text-[13px] font-semibold text-watch-text">
                {signalText(v)}.{v.gps.state === 'never' ? ' It shows on the map after its tracker reports.' : ' The map shows its last known place.'}
                {t?.counted_from && ` Arrival is an estimate, counted from ${t.counted_from === 'depot' ? 'its depot' : 'that place'}.`}
              </div>
            ) : (
              <div className="mt-1 text-[13px] text-muted-ink">
                {v.gps.at_stop ? `GPS: at ${v.gps.at_stop}. The driver hasn’t confirmed the arrival yet.`
                  : `GPS ${v.gps.since}: ${v.gps.parked ? 'parked, ignition off' : v.gps.speed_kmh == null ? 'speed not known' : `${Math.round(v.gps.speed_kmh)} km/h`}`}
              </div>
            ))}
            {v.route_source && (
              <div className={cn('mt-1 text-[13px]', v.route_source === 'fallback' ? 'font-semibold text-watch-text' : 'text-muted-ink')}>
                Route: {ROUTE_LABEL[v.route_source]}
              </div>
            )}
            {v.hours && v.hours.level !== 'ok' && v.hours.warning && (
              <div className={cn('mt-1 text-[13px] font-bold', v.hours.level === 'soon' ? 'text-watch-text' : 'text-act-text')}>
                {v.hours.warning.text}
              </div>
            )}
            {due.length > 0 && (
              <button onClick={onService} className={cn('mt-1 block text-left text-[13px] font-bold underline-offset-2 hover:underline focus-visible:outline-2 focus-visible:outline-amber',
                due[0].status === 'overdue' ? 'text-act-text' : 'text-watch-text')}>
                {due[0].name}: {due[0].text}{due.length > 1 && ` (and ${due.length - 1} more)`}
              </button>
            )}
            <div className={cn('mt-1 flex-wrap items-center gap-x-3 gap-y-1 text-[13px] text-muted-ink', compact ? 'hidden' : 'flex')}>
              <span>{v.unit === 'kWh' ? 'Battery' : 'Fuel'} {v.energy_pct == null ? 'not known' : <><b className={cn('text-ink', v.energy_pct < 20 && 'text-act-text')}>{v.energy_pct}%</b> · {v.range_km} km</>}</span>
              <span>Health <b className="text-ink">{v.health}%</b></span>
              {v.odometer != null && <span>Odometer <b className="text-ink">{v.odometer.toLocaleString('en-GB')} km</b></span>}
              {t?.cargo && <span>{t.cargo} · {t.weight?.toLocaleString()} kg</span>}
              {v.fault && <span className="font-semibold text-act-text">{v.fault}</span>}
              {v.fuel_stop && <span>Stop at {v.fuel_stop} {v.fuel_stop_sample && <SampleTag />}</span>}
            </div>
          </div>
          {t && (
            <div className="text-right">
              <div className={cn('num', compact ? 'text-[18px]' : 'text-[26px]')}>{t.eta}</div>
              <div className="text-[13px] text-muted-ink">{t.deadline ? `deadline ${t.deadline}` : 'arrival'}</div>
            </div>
          )}
          <button onClick={onClose} aria-label="Close" className="flex size-10 items-center justify-center self-start rounded-[12px] text-muted-ink hover:bg-chip">
            <X className="size-5" />
          </button>
        </div>
        <div className="flex flex-wrap gap-2.5">
          {canWrite && primary?.run !== onMessage && <Btn size="lg" onClick={onMessage}>Message {first}</Btn>}
          {energyBtn && primary?.label.startsWith('Review') && (
            <Btn size="lg" onClick={() => { onEnergy() }}>{v.unit === 'kWh' ? 'Charge now' : 'Refuel now'}</Btn>
          )}
          {canWrite && v.mine && v.gps && ['broken', 'service'].includes(v.status) && <Btn size="lg" onClick={() => { onBackInUse() }}>Back in use</Btn>}
          {onWhatIf && !['broken', 'service'].includes(v.status) && <Btn size="lg" onClick={onWhatIf}>What if it breaks down?</Btn>}
          {approval && !approval.can_decide && <p className="self-center text-[13px] text-muted-ink">{approval.blocked_reason}</p>}
          {primary && <Btn tone="primary" size="lg" className="flex-[1_1_220px] text-[16px]" onClick={primary.run}>{primary.label}</Btn>}
        </div>
      </Panel>
    </motion.div>
  )
}
