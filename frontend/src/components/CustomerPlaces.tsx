// Customer addresses: save a name and a position once, then pick it for orders and quotes. Used in New order, From a message
// and Quote. POST /api/places and /api/places/remove; the server checks everything again. No address search: nothing is
// sent to another service.
import { useState } from 'react'
import { MapPinPlus } from 'lucide-react'
import { toast } from 'sonner'
import { t, tr } from '@/i18n'
import { api } from '@/lib/api'
import { FormDialog } from './Dialogs'
import { Btn } from './fm'
import { Field, PlacePicker, field } from './SetupForms'

export interface Place { key: string; name: string; customer?: boolean }
export type End = 'pickup' | 'dropoff'

/** A button that opens the dialog. start: what the new address is for, unless the person chooses otherwise. */
export function AddAddress({ places, start, reload, onUse, className }: {
  places: Place[]
  start: End
  reload: () => Promise<void>
  onUse: (end: End, key: string) => void
  className?: string
}) {
  const [open, setOpen] = useState(false)
  return (
    <div className={className}>
      <Btn type="button" className="min-h-11 px-3 text-[13px]" onClick={() => setOpen(true)}><MapPinPlus className="size-4" />{t.orders.address.add}</Btn>
      {open && <AddressDialog places={places} start={start} reload={reload} onUse={onUse} onClose={() => setOpen(false)} />}
    </div>
  )
}

function AddressDialog({ places, start, reload, onUse, onClose }: {
  places: Place[]; start: End; reload: () => Promise<void>; onUse: (end: End, key: string) => void; onClose: () => void
}) {
  const m = t.orders.address
  const [v, setV] = useState({ name: '', lat: '', lon: '', end: start as End | '' })
  const [busy, setBusy] = useState<string | null>(null)
  const set = (k: 'name' | 'lat' | 'lon') => (e: { target: { value: string } }) => setV(old => ({ ...old, [k]: e.target.value }))
  const own = places.filter(p => p.customer)

  async function save() {
    const r = await api<{ place: { key: string; name: string }; warnings: string[] }>('/api/places', { name: v.name, lat: v.lat, lon: v.lon })
    toast.success(m.saved(r.place.name))
    r.warnings.forEach(w => toast.warning(tr(w)))
    await reload()
    if (v.end) onUse(v.end, r.place.key)
    onClose()
  }

  async function remove(p: Place) {
    setBusy(p.key)
    try {
      await api('/api/places/remove', { key: p.key })
      toast.success(m.removed(p.name))
      await reload()
    } catch (e) { toast.error(e instanceof Error ? e.message : String(e)) }
    finally { setBusy(null) }
  }

  return (
    // the dialog is drawn elsewhere on the page, but React still hands its submit to the order form around the button
    <div onSubmit={e => e.stopPropagation()}>
      <FormDialog title={m.add} help={m.help} submit={m.save} onClose={onClose} onSubmit={save}>
        <Field label={m.name} hint={m.nameHint}>
          <input className={field} value={v.name} onChange={set('name')} required minLength={2} maxLength={80} autoComplete="off" autoFocus /></Field>
        <PlacePicker lat={v.lat} lon={v.lon} label={m.map} onPick={(lat, lon) => setV(old => ({ ...old, lat: String(lat), lon: String(lon) }))} />
        <div className="grid grid-cols-2 gap-3">
          <Field label={t.setup.lat}><input className={field} value={v.lat} onChange={set('lat')} required inputMode="decimal" maxLength={12} autoComplete="off" placeholder="56.95" /></Field>
          <Field label={t.setup.lon}><input className={field} value={v.lon} onChange={set('lon')} required inputMode="decimal" maxLength={12} autoComplete="off" placeholder="24.11" /></Field>
        </div>
        <Field label={m.useAs}>
          <select className={field} value={v.end} onChange={e => setV(old => ({ ...old, end: e.target.value as End | '' }))}>
            <option value="pickup">{t.orders.pickup}</option>
            <option value="dropoff">{t.orders.dropoff}</option>
            <option value="">{m.onlySave}</option>
          </select></Field>
        {own.length > 0 && (
          <details>
            <summary className="flex min-h-11 cursor-pointer items-center text-[14px] font-bold">{m.list(own.length)}</summary>
            <ul className="scroll-thin max-h-[220px] overflow-y-auto">
              {own.map(p => (
                <li key={p.key} className="flex items-center justify-between gap-3 border-t border-line py-1.5 text-[14px]">
                  <span className="min-w-0 break-words">{p.name}</span>
                  <Btn type="button" className="min-h-11 shrink-0 px-3 text-[13px]" disabled={busy !== null} aria-label={t.setup.removeOf(p.name)}
                    onClick={() => remove(p)}>{m.remove}</Btn>
                </li>
              ))}
            </ul>
          </details>
        )}
      </FormDialog>
    </div>
  )
}
