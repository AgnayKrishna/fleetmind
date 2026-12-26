// Which trucks a dispatcher looks after ("My trucks" on their page): only on these can they undo, redo, plan fuel stops and
// set service reminders. Used in the user dialog in Settings; saved with POST /api/users/{username}/trucks.
import { t, tr } from '@/i18n'
import type { FleetState } from '@/lib/types'
import { Btn } from './fm'

export function TruckPicker({ vehicles, value, onChange }: {
  vehicles: FleetState['vehicles']
  value: string[]
  onChange: (ids: string[]) => void
}) {
  const m = t.settings.user
  const all = [...vehicles].sort((a, b) => a.id.localeCompare(b.id))
  return (
    <fieldset className="flex min-w-0 flex-col gap-2">
      <legend className="mb-1 text-[13px] font-bold">{m.assigned} ({m.assignedOf(value.length, all.length)})</legend>
      {!all.length ? <p className="text-[13px] text-muted-ink">{m.addVehicles}</p> : <>
        {!value.length && <p role="status" className="rounded-[12px] bg-watch-tint p-3 text-[13px] text-watch-text">{m.assignHint}</p>}
        <div className="flex flex-wrap gap-2">
          <Btn type="button" className="min-h-11 px-3 text-[13px]" disabled={value.length === all.length} onClick={() => onChange(all.map(v => v.id))}>{m.assignAll}</Btn>
          <Btn type="button" className="min-h-11 px-3 text-[13px]" disabled={!value.length} onClick={() => onChange([])}>{m.assignNone}</Btn>
        </div>
        <ul className="scroll-thin max-h-[230px] overflow-y-auto rounded-[12px] border border-line">
          {all.map(v => (
            <li key={v.id}>
              <label className="flex min-h-11 cursor-pointer items-center gap-3 px-3 text-[14px] hover:bg-chip">
                <input type="checkbox" className="size-5 shrink-0 accent-[var(--fm-amber)]" checked={value.includes(v.id)}
                  onChange={e => onChange(e.target.checked ? [...value, v.id] : value.filter(x => x !== v.id))} />
                <span className="min-w-0 break-words"><b>{v.id}</b> <span className="text-muted-ink">{tr(v.driver)}</span></span>
              </label>
            </li>
          ))}
        </ul>
      </>}
    </fieldset>
  )
}
