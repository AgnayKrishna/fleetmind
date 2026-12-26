// Fuel card and mileage files (company admin). Step 1 reads and checks the file on the server (nothing is saved). Step 2
// saves the good rows; rows with an error and rows that are there already are left out. POST /api/fuel/preview, /import.
import { useState } from 'react'
import { FileUp } from 'lucide-react'
import { toast } from 'sonner'
import { date, num, t, tr } from '@/i18n'
import { Dialog, DialogContent, DialogDescription, DialogTitle } from '@/components/ui/dialog'
import { api } from '@/lib/api'
import { cn } from '@/lib/utils'
import { Badge, Btn, SampleTag } from './fm'
import { toBase64 } from './SetupImport'

type Kind = 'fuel' | 'mileage'
interface Issue { row: number; column: string | null; message: string }
interface Row {
  _row: number; vehicle_id: string; date: string; time: string | null; odometer_km: number | null
  product?: string | null; quantity?: number | null; unit?: string | null; amount?: number | null; currency?: string | null
}
interface Preview {
  summary: string; sample: boolean; rows: Row[]; other: Row[]; ignored: string[]; refused: number
  errors: Issue[]; warnings: Issue[]; duplicates: Issue[]
  counts: Record<'rows' | 'other' | 'errors' | 'warnings' | 'duplicates', number>
  needs: { date_order: boolean; decimal: boolean }
}
interface Choices { date_order: string; decimal: string }

const KINDS: { id: Kind; example: string }[] = [
  { id: 'fuel', example: 'date,plate,litres,amount,currency,product,odometer\n2026-12-01 14:05,AB-1234,310.5,465.75,EUR,Diesel,184200' },
  { id: 'mileage', example: 'date,plate,odometer\n2026-12-01,AB-1234,184200' },
]
const NONE: Choices = { date_order: '', decimal: '' }
const SHOWN = 100      // rows in the preview table; the counts are always complete

const text = (e: unknown) => (e instanceof Error ? e.message : String(e))
const select = 'min-h-10 rounded-[12px] border border-line bg-chip px-3 text-[14px] text-ink outline-none focus-visible:border-amber'

function Issues({ title, tone, items, total }: { title: string; tone: string; items: Issue[]; total: number }) {
  if (!items.length) return null
  return (
    <section aria-label={title} className="rounded-[14px] bg-[var(--fm-solid)] p-3 text-[13px]">
      <h3 className={cn('font-extrabold', tone)}>{title} ({total})</h3>
      <ul className="mt-1 max-h-36 list-disc overflow-y-auto pl-5">
        {items.map((i, n) => <li key={n}>{t.fuel.issue(i.row, i.column && tr(i.column), tr(i.message))}</li>)}
        {total > items.length && <li className="text-muted-ink">{t.fuel.more(total - items.length)}</li>}
      </ul>
    </section>
  )
}

export function FuelImportDialog({ open, onClose, onSaved }: { open: boolean; onClose: () => void; onSaved: () => void }) {
  const m = t.fuel, label = (x: Kind) => (x === 'fuel' ? m.fuelCard : m.mileage)
  const [kind, setKind] = useState<Kind>('fuel')
  const [file, setFile] = useState<{ name: string; b64: string } | null>(null)
  const [choices, setChoices] = useState<Choices>(NONE)
  const [preview, setPreview] = useState<Preview | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  function reset(k?: Kind) { if (k) setKind(k); setFile(null); setChoices(NONE); setPreview(null); setErr(null) }
  const body = (f: { name: string; b64: string }, c: Choices) =>
    ({ kind, filename: f.name, content_b64: f.b64, date_order: c.date_order || null, decimal: c.decimal || null })

  async function check(f: { name: string; b64: string }, c: Choices) {
    setBusy(true); setErr(null)
    try { setPreview(await api<Preview>('/api/fuel/preview', body(f, c))) }
    catch (e) { setPreview(null); setErr(text(e)) }
    finally { setBusy(false) }
  }

  async function choose(f: File | undefined) {
    if (!f) return
    reset()
    if (f.size > 1_000_000) { setErr(m.tooBig); return }
    const next = { name: f.name, b64: toBase64(await f.arrayBuffer()) }
    setFile(next)
    await check(next, NONE)
  }

  function pick(key: keyof Choices, value: string) {
    const next = { ...choices, [key]: value }
    setChoices(next)
    if (file) check(file, next)
  }

  async function save() {
    if (!file) return
    setBusy(true); setErr(null)
    try {
      const r = await api<{ import: { rows: number; duplicates: number }; odometers: string[] }>('/api/fuel/import', body(file, choices))
      toast.success(m.savedRows(r.import.rows, r.import.duplicates, r.odometers.length))
      reset(); onSaved(); onClose()
    } catch (e) { setErr(text(e)) }
    finally { setBusy(false) }
  }

  const k = KINDS.find(x => x.id === kind)!
  const rows = preview ? [...preview.rows, ...preview.other].sort((a, b) => a._row - b._row) : []
  const good = preview ? preview.counts.rows + preview.counts.other : 0
  return (
    <Dialog open={open} onOpenChange={o => { if (!o && !busy) { reset(); onClose() } }}>
      <DialogContent className="glass max-h-[92vh] max-w-[760px] overflow-y-auto rounded-[22px] border-0 p-6 text-ink sm:max-w-[760px]">
        <DialogTitle className="text-[20px] font-extrabold tracking-[-0.3px]">{m.importButton}</DialogTitle>
        <DialogDescription className="text-[13px] text-muted-ink">
          {m.importHelp}
        </DialogDescription>
        <div role="tablist" aria-label={m.whatToImport} className="flex gap-2">
          {KINDS.map(x => (
            <button key={x.id} role="tab" aria-selected={kind === x.id} disabled={busy} onClick={() => reset(x.id)}
              className={cn('min-h-9 rounded-full px-3.5 text-[13px] font-bold', kind === x.id ? 'bg-ink text-[var(--fm-solid)]' : 'bg-chip text-ink')}>
              {label(x.id)}
            </button>
          ))}
        </div>
        <p className="text-[13px] leading-[1.5]">{m.kindHelp[kind]} {m.columnNames}</p>
        <pre className="rounded-[12px] break-words whitespace-pre-wrap bg-chip p-2.5 text-[12px]">{k.example}</pre>
        <label className={cn('flex min-h-12 cursor-pointer items-center justify-center gap-2 rounded-[14px] border-2 border-dashed border-line px-4 text-[14px] font-bold focus-within:border-amber hover:border-amber',
          busy && 'pointer-events-none opacity-60')}>
          <FileUp className="size-4" />{file ? m.chooseAnother(file.name) : m.chooseFile}
          <input type="file" accept=".csv,.xlsx,text/csv,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet" className="sr-only"
            disabled={busy} onChange={e => { choose(e.target.files?.[0]); e.target.value = '' }} />
        </label>
        {busy && <p className="text-[13px] text-muted-ink">{m.working}</p>}
        {err && <p role="alert" className="text-[13px] font-bold text-act-text">{err}</p>}
        {preview && <>
          {(preview.needs.date_order || preview.needs.decimal || choices.date_order || choices.decimal) && (
            <div className="flex flex-wrap gap-4 rounded-[14px] bg-watch-tint p-3 text-[13px] text-watch-text">
              {(preview.needs.date_order || choices.date_order) && (
                <label className="flex flex-col gap-1 font-bold">{m.datesHow}
                  <select className={select} value={choices.date_order} disabled={busy} onChange={e => pick('date_order', e.target.value)}>
                    <option value="">{m.choose}</option><option value="dmy">{m.dayFirst}</option><option value="mdy">{m.monthFirst}</option>
                  </select>
                </label>
              )}
              {(preview.needs.decimal || choices.decimal) && (
                <label className="flex flex-col gap-1 font-bold">{m.decimalHow}
                  <select className={select} value={choices.decimal} disabled={busy} onChange={e => pick('decimal', e.target.value)}>
                    <option value="">{m.choose}</option><option value=",">{m.comma}</option><option value=".">{m.point}</option>
                  </select>
                </label>
              )}
            </div>
          )}
          <div className="flex flex-wrap items-center gap-2">
            <Badge tone={preview.counts.errors ? 'act' : 'good'} className="whitespace-normal">{tr(preview.summary)}</Badge>
            {preview.sample && <SampleTag />}
            {preview.ignored.length > 0 && <span className="text-[12px] text-muted-ink">{m.notUsed(preview.ignored.join(', '))}</span>}
          </div>
          <Issues title={m.errors} tone="text-act-text" items={preview.errors} total={preview.counts.errors} />
          <Issues title={m.warnings} tone="text-watch-text" items={preview.warnings} total={preview.counts.warnings} />
          <Issues title={m.duplicates} tone="text-muted-ink" items={preview.duplicates.slice(0, 50)} total={preview.counts.duplicates} />
          {rows.length > 0 && (
            <div className="scroll-thin max-h-56 min-h-32 overflow-auto rounded-[14px] bg-[var(--fm-solid)]">
              <table className="w-full text-left text-[13px]">
                <thead className="sticky top-0 bg-[var(--fm-solid)] text-muted-ink">
                  <tr>{[m.col.row, m.col.date, m.vehicle, ...(kind === 'fuel' ? [m.col.product, m.col.quantity, m.col.amount] : []), m.col.odometer].map(h => <th key={h} className="px-2 py-1.5">{h}</th>)}</tr>
                </thead>
                <tbody>
                  {rows.slice(0, SHOWN).map(r => (
                    <tr key={r._row} className="border-t border-line">
                      <td className="px-2 py-1.5 text-muted-ink">{r._row}</td>
                      <td className="px-2 py-1.5 whitespace-nowrap">{date(r.date)} {r.time?.slice(0, 5)}</td>
                      <td className="px-2 py-1.5 font-bold">{r.vehicle_id}</td>
                      {kind === 'fuel' && <>
                        <td className="px-2 py-1.5">{r.product ?? '—'}</td>
                        <td className="px-2 py-1.5">{r.quantity == null ? '—' : `${num(r.quantity)} ${tr(r.unit ?? '')}`}</td>
                        <td className="px-2 py-1.5">{r.amount == null ? '—' : `${num(r.amount, 2)} ${r.currency ?? ''}`}</td>
                      </>}
                      <td className="px-2 py-1.5">{r.odometer_km == null ? '—' : `${num(r.odometer_km)} ${t.common.km}`}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
              {good > Math.min(rows.length, SHOWN) && <p className="border-t border-line px-2 py-1.5 text-[12px] text-muted-ink">{m.firstRows(Math.min(rows.length, SHOWN), good)}</p>}
            </div>
          )}
          <div className="flex flex-wrap justify-end gap-2">
            <Btn disabled={busy} onClick={() => { reset(); onClose() }}>{t.common.cancel}</Btn>
            <Btn tone="primary" disabled={busy || good === 0} onClick={save}>
              {good === 0 ? m.nothingNew : m.saveRows(good, preview.refused)}
            </Btn>
          </div>
        </>}
      </DialogContent>
    </Dialog>
  )
}
