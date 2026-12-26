// Company setup from a file (company admin): vehicles, drivers and depots from a CSV or Excel file.
// Step 1 reads and checks the file on the server (nothing is saved) and shows the rows and every error with its
// row and column. Step 2 saves, and only a file without errors can be saved.
import { useEffect, useState } from 'react'
import { FileUp } from 'lucide-react'
import { toast } from 'sonner'
import { pick, t, tr } from '@/i18n'
import { Dialog, DialogContent, DialogDescription, DialogTitle } from '@/components/ui/dialog'
import { api } from '@/lib/api'
import { cn } from '@/lib/utils'
import { Badge, Btn } from './fm'
import { UndoReplace } from './UndoReplace'

type Kind = 'depots' | 'vehicles' | 'drivers'
interface Issue { row: number; column: string | null; message: string }
interface Preview { summary: string; rows: Record<string, unknown>[]; errors: Issue[]; warnings: Issue[]; ignored: string[]; replaces?: string[] }

/** The column names in a file are English in every language; the texts are in t.fleet.kind and kindHelp. */
const KINDS: { id: Kind; example: string }[] = [
  { id: 'depots', example: 'name,lat,lon\nValmiera yard,57.54,25.42' },
  { id: 'vehicles', example: 'id,type,home depot,driver,capacity kg\nAB-1234,diesel truck,Valmiera yard,Ilze Ozola,18000' },
  { id: 'drivers', example: 'name,vehicle,phone,licence\nIlze Ozola,AB-1234,+371 20000000,CE' },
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

/** start: what it opens with. */
export function SetupImportDialog({ open, onClose, start = 'vehicles' }: { open: boolean; onClose: () => void; start?: Kind }) {
  const [kind, setKind] = useState<Kind>(start)
  useEffect(() => { if (open) setKind(start) }, [open, start])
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
    if (f.size > 1_000_000) { setErr(t.fleet.tooBig); return }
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
      toast.success(`${t.fleet.kind[kind]}. ${t.fleet.savedRows(r.added.length, r.updated.length)}`
        + (r.removed?.length ? `; ${t.fleet.samplesRemoved(r.removed.length)}` : ''))
      if (r.removed?.length) setSamples(s => Math.max(0, s - r.removed!.length))
      reset()
      onClose()
    } catch (e) { setErr(e instanceof Error ? e.message : String(e)) }
    finally { setBusy(false) }
  }

  const example = KINDS.find(x => x.id === kind)!.example
  const issue = (i: Issue) => t.fleet.issue(i.row, i.column, tr(i.message))
  return (
    <Dialog open={open} onOpenChange={o => { if (!o) { reset(); onClose() } }}>
      <DialogContent className="glass max-h-[92vh] max-w-[720px] overflow-y-auto rounded-[22px] border-0 p-6 text-ink sm:max-w-[720px]">
        <DialogTitle className="text-[20px] font-extrabold tracking-[-0.3px]">{t.fleet.setup}</DialogTitle>
        <DialogDescription className="text-[13px] text-muted-ink">
          {t.fleet.setupHelp}
        </DialogDescription>
        <UndoReplace onDone={() => { reset(); onClose() }} />
        <div role="tablist" aria-label={t.fleet.whatToImport} className="flex flex-wrap gap-2">
          {KINDS.map(x => (
            <button key={x.id} role="tab" aria-selected={kind === x.id} onClick={() => reset(x.id)}
              className={cn('min-h-9 rounded-full px-3.5 text-[13px] font-bold', kind === x.id ? 'bg-ink text-[var(--fm-solid)]' : 'bg-chip text-ink')}>
              {t.fleet.kind[x.id]}
            </button>
          ))}
        </div>
        <p className="text-[13px] leading-[1.5]">{t.fleet.kindHelp[kind]} {t.fleet.firstRow}</p>
        <pre className="rounded-[12px] break-words whitespace-pre-wrap bg-chip p-2.5 text-[12px]">{example}</pre>
        {kind === 'vehicles' && samples > 0 && (
          <label className="flex items-start gap-2.5 rounded-[14px] bg-chip p-3 text-[14px]">
            <input type="checkbox" checked={replace} disabled={busy} onChange={e => toggleReplace(e.target.checked)}
              className="mt-0.5 size-5 shrink-0 accent-[var(--fm-amber)]" />
            <span>
              <b>{t.fleet.replaceSamples(samples)}</b>
              <span className="mt-0.5 block text-[13px] text-muted-ink">
                {t.fleet.replaceHelp}
              </span>
            </span>
          </label>
        )}
        <label className={cn('flex min-h-12 cursor-pointer items-center justify-center gap-2 rounded-[14px] border-2 border-dashed border-line px-4 text-[14px] font-bold hover:border-amber',
          busy && 'pointer-events-none opacity-60')}>
          <FileUp className="size-4" />{file ? t.fleet.chooseAnother(file.name) : t.fleet.chooseFile}
          <input type="file" accept=".csv,.xlsx,text/csv,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet" className="sr-only"
            onChange={e => { choose(e.target.files?.[0]); e.target.value = '' }} />
        </label>
        {busy && <p className="text-[13px] text-muted-ink">{t.fleet.reading}</p>}
        {err && <p role="alert" className="text-[13px] font-bold text-act-text">{err}</p>}
        {preview && <>
          <div className="flex flex-wrap items-center gap-2">
            <Badge tone={preview.errors.length ? 'act' : 'good'}>{tr(preview.summary)}</Badge>
            {preview.ignored.length > 0 && <span className="text-[12px] text-muted-ink">{t.fleet.notUsed(preview.ignored.join(', '))}</span>}
          </div>
          {preview.errors.length > 0 && (
            <section aria-label={t.fleet.errors} className="rounded-[14px] bg-[var(--fm-solid)] p-3 text-[13px]">
              <h3 className="font-extrabold text-act-text">{t.fleet.fixThese}</h3>
              <ul className="mt-1 max-h-40 list-disc overflow-y-auto pl-5">{preview.errors.map((i, n) => <li key={n}>{issue(i)}</li>)}</ul>
            </section>
          )}
          {preview.warnings.length > 0 && (
            <section aria-label={t.fleet.warnings} className="rounded-[14px] bg-[var(--fm-solid)] p-3 text-[13px]">
              <h3 className="font-extrabold text-watch-text">{t.fleet.checkThese}</h3>
              <ul className="mt-1 max-h-32 list-disc overflow-y-auto pl-5">{preview.warnings.map((i, n) => <li key={n}>{issue(i)}</li>)}</ul>
            </section>
          )}
          {preview.rows.length > 0 && (
            <div className="scroll-thin max-h-56 overflow-auto rounded-[14px] bg-[var(--fm-solid)]">
              <table className="w-full text-left text-[13px]">
                <thead className="sticky top-0 bg-[var(--fm-solid)] text-muted-ink">
                  <tr><th className="px-2 py-1.5">{t.fleet.row}</th>{COLS[kind].map(c => <th key={c} className="px-2 py-1.5">{pick(t.fleet.column, c) ?? c}</th>)}</tr>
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
          <div className="flex flex-wrap justify-end gap-2">
            <Btn onClick={() => { reset(); onClose() }}>{t.common.cancel}</Btn>
            <Btn tone="primary" disabled={busy || preview.errors.length > 0 || preview.rows.length === 0} onClick={save}>
              {preview.errors.length ? t.fleet.fixToSave
                : preview.replaces?.length ? t.fleet.saveAndRemove(preview.rows.length, preview.replaces.length)
                : t.fleet.save[kind](preview.rows.length)}
            </Btn>
          </div>
        </>}
      </DialogContent>
    </Dialog>
  )
}
