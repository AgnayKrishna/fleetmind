// Company setup from a file (company admin): vehicles, drivers and depots from a CSV or Excel file.
// Step 1 reads and checks the file on the server (nothing is saved) and shows the rows and every error with its
// row and column. Step 2 saves, and only a file without errors can be saved.
import { useEffect, useState } from 'react'
import { FileUp } from 'lucide-react'
import { toast } from 'sonner'
import { Dialog, DialogContent, DialogDescription, DialogTitle } from '@/components/ui/dialog'
import { api } from '@/lib/api'
import { cn } from '@/lib/utils'
import { Badge, Btn } from './fm'

type Kind = 'depots' | 'vehicles' | 'drivers'
interface Issue { row: number; column: string | null; message: string }
interface Preview { summary: string; rows: Record<string, unknown>[]; errors: Issue[]; warnings: Issue[]; ignored: string[]; replaces?: string[] }

const KINDS: { id: Kind; label: string; help: string; example: string }[] = [
  { id: 'depots', label: 'Depots', help: 'Columns: name, lat, lon (key is optional).', example: 'name,lat,lon\nValmiera yard,57.54,25.42' },
  { id: 'vehicles', label: 'Vehicles', help: 'Columns: id (plate), type (diesel truck, diesel van, electric truck, electric van), home depot. Optional: driver, capacity kg, height m, width m, length m, weight kg, axles, odometer km.',
    example: 'id,type,home depot,driver,capacity kg\nAB-1234,diesel truck,Valmiera yard,Ilze Ozola,18000' },
  { id: 'drivers', label: 'Drivers', help: 'Columns: name. Optional: vehicle (plate), phone, licence.', example: 'name,vehicle,phone,licence\nIlze Ozola,AB-1234,+371 20000000,CE' },
]
const COLS: Record<Kind, string[]> = {
  depots: ['key', 'name', 'lat', 'lon'],
  vehicles: ['id', 'type', 'home_depot', 'driver', 'capacity_kg'],
  drivers: ['name', 'vehicle_id', 'phone', 'licence'],
}

export function toBase64(buf: ArrayBuffer) {
  const bytes = new Uint8Array(buf)
  let s = ''
  for (let i = 0; i < bytes.length; i += 0x8000) s += String.fromCharCode(...bytes.subarray(i, i + 0x8000))
  return btoa(s)
}

export function SetupImportDialog({ open, onClose }: { open: boolean; onClose: () => void }) {
  const [kind, setKind] = useState<Kind>('vehicles')
  const [file, setFile] = useState<{ name: string; b64: string } | null>(null)
  const [preview, setPreview] = useState<Preview | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [samples, setSamples] = useState(0)          // sample vehicles still on the fleet
  const [replace, setReplace] = useState(false)      // vehicles: the file replaces the sample fleet
  useEffect(() => {
    if (open) api<{ sample_vehicles: number }>('/api/setup').then(d => setSamples(d.sample_vehicles)).catch(() => setSamples(0))
  }, [open])
  const replacing = kind === 'vehicles' && replace && samples > 0

  function reset(k?: Kind) { if (k) setKind(k); setFile(null); setPreview(null); setErr(null); setReplace(false) }

  async function check(next: { name: string; b64: string }, rep: boolean) {
    setBusy(true)
    try { setPreview(await api<Preview>('/api/setup/preview', { kind, filename: next.name, content_b64: next.b64, replace_sample: rep })) }
    catch (e) { setErr(e instanceof Error ? e.message : String(e)) }
    finally { setBusy(false) }
  }

  async function choose(f: File | undefined) {
    if (!f) return
    setErr(null); setPreview(null)
    if (f.size > 1_000_000) { setErr('The file is too big (at most 1000 kB).'); return }
    const next = { name: f.name, b64: toBase64(await f.arrayBuffer()) }
    setFile(next)
    await check(next, replacing)
  }

  async function toggleReplace(on: boolean) {
    setReplace(on)
    if (file) await check(file, kind === 'vehicles' && on && samples > 0)
  }

  async function save() {
    if (!file) return
    setBusy(true)
    try {
      const r = await api<{ added: string[]; updated: string[]; removed?: string[] }>('/api/setup/import',
        { kind, filename: file.name, content_b64: file.b64, replace_sample: replacing })
      toast.success(`Saved: ${r.added.length} new, ${r.updated.length} updated ${kind}`
        + (r.removed?.length ? `; ${r.removed.length} sample vehicles removed` : ''))
      if (r.removed?.length) setSamples(s => Math.max(0, s - r.removed!.length))
      reset()
      onClose()
    } catch (e) { setErr(e instanceof Error ? e.message : String(e)) }
    finally { setBusy(false) }
  }

  const k = KINDS.find(x => x.id === kind)!
  const issue = (i: Issue) => `Row ${i.row}${i.column ? `, ${i.column}` : ''}: ${i.message}`
  return (
    <Dialog open={open} onOpenChange={o => { if (!o) { reset(); onClose() } }}>
      <DialogContent className="glass max-h-[92vh] max-w-[720px] overflow-y-auto rounded-[22px] border-0 p-6 text-ink sm:max-w-[720px]">
        <DialogTitle className="text-[20px] font-extrabold tracking-[-0.3px]">Company setup from a file</DialogTitle>
        <DialogDescription className="text-[13px] text-muted-ink">
          Import your own depots, vehicles and drivers from a CSV or Excel (.xlsx) file. You see every row and every problem first; nothing is saved until you press Save. Import depots first, then vehicles, then drivers.
        </DialogDescription>
        <div role="tablist" aria-label="What to import" className="flex gap-2">
          {KINDS.map(x => (
            <button key={x.id} role="tab" aria-selected={kind === x.id} onClick={() => reset(x.id)}
              className={cn('min-h-9 rounded-full px-3.5 text-[13px] font-bold', kind === x.id ? 'bg-ink text-[var(--fm-solid)]' : 'bg-chip text-ink')}>
              {x.label}
            </button>
          ))}
        </div>
        <p className="text-[13px] leading-[1.5]">{k.help} The first row names the columns.</p>
        <pre className="overflow-x-auto rounded-[12px] bg-chip p-2.5 text-[12px]">{k.example}</pre>
        {kind === 'vehicles' && samples > 0 && (
          <label className="flex items-start gap-2.5 rounded-[14px] bg-chip p-3 text-[14px]">
            <input type="checkbox" checked={replace} disabled={busy} onChange={e => toggleReplace(e.target.checked)}
              className="mt-0.5 size-5 shrink-0 accent-[var(--fm-amber)]" />
            <span>
              <b>Replace the {samples} sample vehicles with the vehicles in this file</b>
              <span className="mt-0.5 block text-[13px] text-muted-ink">
                The sample vehicles leave the map and the fleet list. Orders they were on go back to the queue (a load on board is
                handed over where the vehicle is). This stays after a restart.
              </span>
            </span>
          </label>
        )}
        <label className={cn('flex min-h-12 cursor-pointer items-center justify-center gap-2 rounded-[14px] border-2 border-dashed border-line px-4 text-[14px] font-bold hover:border-amber',
          busy && 'pointer-events-none opacity-60')}>
          <FileUp className="size-4" />{file ? `${file.name} · choose another file` : 'Choose a CSV or Excel file'}
          <input type="file" accept=".csv,.xlsx,text/csv,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet" className="sr-only"
            onChange={e => { choose(e.target.files?.[0]); e.target.value = '' }} />
        </label>
        {busy && <p className="text-[13px] text-muted-ink">Reading…</p>}
        {err && <p role="alert" className="text-[13px] font-bold text-act-text">{err}</p>}
        {preview && <>
          <div className="flex flex-wrap items-center gap-2">
            <Badge tone={preview.errors.length ? 'act' : 'good'}>{preview.summary}</Badge>
            {preview.ignored.length > 0 && <span className="text-[12px] text-muted-ink">Columns not used: {preview.ignored.join(', ')}</span>}
          </div>
          {preview.errors.length > 0 && (
            <section aria-label="Errors" className="rounded-[14px] bg-[var(--fm-solid)] p-3 text-[13px]">
              <h3 className="font-extrabold text-act-text">Fix these in the file, then choose it again. Nothing has been saved.</h3>
              <ul className="mt-1 max-h-40 list-disc overflow-y-auto pl-5">{preview.errors.map((i, n) => <li key={n}>{issue(i)}</li>)}</ul>
            </section>
          )}
          {preview.warnings.length > 0 && (
            <section aria-label="Warnings" className="rounded-[14px] bg-[var(--fm-solid)] p-3 text-[13px]">
              <h3 className="font-extrabold text-watch-text">Check these (they don't stop the import)</h3>
              <ul className="mt-1 max-h-32 list-disc overflow-y-auto pl-5">{preview.warnings.map((i, n) => <li key={n}>{issue(i)}</li>)}</ul>
            </section>
          )}
          {preview.rows.length > 0 && (
            <div className="scroll-thin max-h-56 overflow-auto rounded-[14px] bg-[var(--fm-solid)]">
              <table className="w-full text-left text-[13px]">
                <thead className="sticky top-0 bg-[var(--fm-solid)] text-muted-ink">
                  <tr><th className="px-2 py-1.5">Row</th>{COLS[kind].map(c => <th key={c} className="px-2 py-1.5">{c.replace('_', ' ')}</th>)}</tr>
                </thead>
                <tbody>
                  {preview.rows.map(r => (
                    <tr key={String(r._row)} className="border-t border-line">
                      <td className="px-2 py-1.5 text-muted-ink">{String(r._row)}</td>
                      {COLS[kind].map(c => <td key={c} className="px-2 py-1.5">{r[c] == null || r[c] === '' ? '—' : String(r[c])}</td>)}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          <div className="flex justify-end gap-2">
            <Btn onClick={() => { reset(); onClose() }}>Cancel</Btn>
            <Btn tone="primary" disabled={busy || preview.errors.length > 0 || preview.rows.length === 0} onClick={save}>
              {preview.errors.length ? 'Fix the errors to save'
                : preview.replaces?.length ? `Save ${preview.rows.length} ${kind} and remove ${preview.replaces.length} sample vehicles`
                : `Save ${preview.rows.length} ${kind}`}
            </Btn>
          </div>
        </>}
      </DialogContent>
    </Dialog>
  )
}
