// One depot, vehicle or driver typed in by hand (company setup, company admin only). POST /api/setup/add checks it like a
// row of an imported file; every mistake is shown in the form and nothing is saved.
import { useEffect, useRef, useState, type ReactNode } from 'react'
import * as maplibregl from 'maplibre-gl'
import { toast } from 'sonner'
import { t, tr } from '@/i18n'
import { api } from '@/lib/api'
import { baseStyle } from './map/FleetMap'
import { FormDialog } from './Dialogs'

export type Kind = 'depots' | 'vehicles' | 'drivers'
export const field = 'min-h-11 w-full rounded-[12px] border border-line bg-chip px-3 text-[16px] font-normal text-ink outline-none focus-visible:border-amber disabled:opacity-60'
const TYPES = ['truck_diesel', 'van_diesel', 'truck_ev', 'van_ev'] as const

export function Field({ label, hint, children }: { label: string; hint?: string; children: ReactNode }) {
  return (
    <label className="flex min-w-0 flex-col gap-1 text-[13px] font-bold">{label}{children}
      {hint && <span className="text-[12px] font-normal text-muted-ink">{hint}</span>}
    </label>
  )
}

/** A small map to click on. The coordinates can also be typed, so nobody needs a mouse. */
export function PlacePicker({ lat, lon, onPick, label }: { lat: string; lon: string; onPick: (lat: number, lon: number) => void; label?: string }) {
  const box = useRef<HTMLDivElement>(null)
  const map = useRef<maplibregl.Map | null>(null)
  const pin = useRef<maplibregl.Marker | null>(null)
  const pick = useRef(onPick)
  useEffect(() => { pick.current = onPick })
  useEffect(() => {
    if (!box.current) return
    const m = new maplibregl.Map({
      container: box.current, style: baseStyle(document.documentElement.classList.contains('dark') ? 'dark' : 'light'),
      center: [24.3, 56.95], zoom: 6, minZoom: 4, maxZoom: 17, dragRotate: false, pitchWithRotate: false, attributionControl: { compact: true },
    })
    m.touchZoomRotate.disableRotation()
    m.addControl(new maplibregl.NavigationControl({ showCompass: false }), 'bottom-right')
    m.on('click', e => pick.current(Number(e.lngLat.lat.toFixed(5)), Number(e.lngLat.lng.toFixed(5))))
    map.current = m
    return () => { m.remove(); map.current = null; pin.current = null }
  }, [])
  useEffect(() => {
    const m = map.current, y = Number(lat.replace(',', '.')), x = Number(lon.replace(',', '.'))
    if (!m) return
    if (!lat.trim() || !lon.trim() || !(Math.abs(y) <= 85) || !(Math.abs(x) <= 180)) { pin.current?.remove(); pin.current = null; return }
    pin.current ??= new maplibregl.Marker({ color: '#F2A42B' }).setLngLat([x, y]).addTo(m)
    pin.current.setLngLat([x, y])
    if (!m.getBounds().contains([x, y])) m.jumpTo({ center: [x, y], zoom: 10 })
  }, [lat, lon])
  return <div ref={box} role="application" aria-label={label ?? t.setup.map} className="h-[220px] w-full overflow-hidden rounded-[14px] border border-line" />
}

export function AddDialog({ kind, depots, vehicles, onClose, onAdded }: {
  kind: Kind
  depots: { key: string; name: string }[]
  vehicles: { id: string; driver: string | null }[]
  onClose: () => void
  onAdded: () => void
}) {
  const [v, setV] = useState((): Record<string, string> => (
    kind === 'vehicles' ? { type: 'truck_diesel', home_depot: depots[0]?.key ?? '' }
      : kind === 'drivers' ? { vehicle_id: vehicles.find(x => !x.driver)?.id ?? '' } : {}))
  const m = t.setup
  const set = (k: string) => (e: { target: { value: string } }) => setV(old => ({ ...old, [k]: e.target.value }))
  const input = (k: string, more: React.InputHTMLAttributes<HTMLInputElement> = {}) =>
    <input className={field} value={v[k] ?? ''} onChange={set(k)} maxLength={80} autoComplete="off" {...more} />
  const number = (k: string, label: string) => <Field key={k} label={label}>{input(k, { inputMode: 'decimal', maxLength: 12 })}</Field>

  async function submit() {
    const values = Object.fromEntries(Object.entries(v).filter(([, x]) => x.trim()))
    const r = await api<{ warnings: string[] }>('/api/setup/add', { kind, values })
    toast.success(t.setup.added(v.name ?? v.id))
    r.warnings.forEach(w => toast.warning(tr(w)))
    onAdded()
  }

  return (
    <FormDialog title={{ depots: m.addDepot, vehicles: m.addVehicle, drivers: m.addDriver }[kind]} submit={m.add} onClose={onClose} onSubmit={submit}
      help={{ depots: m.depotHelp, vehicles: m.vehicleHelp, drivers: m.driverHelp }[kind]}>
      {kind === 'depots' && <>
        <Field label={m.depotName} hint={m.depotNameHint}>{input('name', { required: true, autoFocus: true })}</Field>
        <PlacePicker lat={v.lat ?? ''} lon={v.lon ?? ''} onPick={(lat, lon) => setV(old => ({ ...old, lat: String(lat), lon: String(lon) }))} />
        <div className="grid grid-cols-2 gap-3">
          <Field label={m.lat}>{input('lat', { required: true, inputMode: 'decimal', placeholder: '56.95' })}</Field>
          <Field label={m.lon}>{input('lon', { required: true, inputMode: 'decimal', placeholder: '24.11' })}</Field>
        </div>
      </>}
      {kind === 'vehicles' && <>
        <Field label={m.plate} hint={m.plateHint}>{input('id', { required: true, autoFocus: true, maxLength: 16, autoCapitalize: 'characters', spellCheck: false })}</Field>
        <div className="grid gap-3 sm:grid-cols-2">
          <Field label={m.type}>
            <select className={field} value={v.type} onChange={set('type')}>{TYPES.map(k => <option key={k} value={k}>{t.common.type[k]}</option>)}</select></Field>
          <Field label={m.home}>
            <select className={field} value={v.home_depot} onChange={set('home_depot')} required>{depots.map(d => <option key={d.key} value={d.key}>{d.name}</option>)}</select></Field>
        </div>
        <Field label={m.capacity} hint={m.usual}>{input('capacity_kg', { inputMode: 'decimal', maxLength: 12 })}</Field>
        <details>
          <summary className="flex min-h-11 cursor-pointer items-center text-[14px] font-bold">{m.size}</summary>
          <div className="grid grid-cols-2 gap-3 pt-1">
            {number('height_m', m.height)}{number('width_m', m.width)}{number('length_m', m.length)}{number('weight_kg', m.weight)}
            {number('axles', m.axles)}{number('odometer_km', m.odometer)}
          </div>
        </details>
      </>}
      {kind === 'drivers' && <>
        <Field label={m.driverName}>{input('name', { required: true, autoFocus: true, maxLength: 60 })}</Field>
        <Field label={m.vehicle}>
          <select className={field} value={v.vehicle_id} onChange={set('vehicle_id')}>
            <option value="">{m.noVehicle}</option>
            {vehicles.map(x => <option key={x.id} value={x.id}>{x.driver ? `${x.id} (${x.driver})` : x.id}</option>)}
          </select></Field>
        <div className="grid gap-3 sm:grid-cols-2">
          <Field label={m.phone}>{input('phone', { type: 'tel', maxLength: 24, placeholder: '+371 20000000' })}</Field>
          <Field label={m.licence}>{input('licence', { maxLength: 20, placeholder: 'CE' })}</Field>
        </div>
      </>}
    </FormDialog>
  )
}
