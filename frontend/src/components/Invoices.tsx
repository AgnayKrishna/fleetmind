// Invoices (company admin): make an invoice for a delivered order, then print it or download it. Company details
// come from Settings, VAT is Latvian 21%, numbers run on per company. Nothing is ever sent to the customer.
// GET /api/invoices, POST /api/invoices, GET /api/invoices/{number}.html, GET /api/invoices/{number}.pdf
import { useCallback, useEffect, useState } from 'react'
import { Download, FileDown, FileText, Printer } from 'lucide-react'
import { toast } from 'sonner'
import { API, api, authHeaders } from '@/lib/api'
import { eur, net } from '@/lib/fleet'
import { Btn, Panel, SampleTag } from './fm'

interface Invoice {
  number: string; order_id: string; issued: string; due: string; buyer: { name: string }
  net: number; vat: number; total: number; vat_rate: number; sample?: boolean
}
interface Ready { order_id: string; pickup: string; dropoff: string; weight: number; customer: string | null; price_eur: number | null; sample: boolean }
interface List { invoices: Invoice[]; ready: Ready[]; missing: string[]; vat_rate: number }

const place = (n: string) => n.replace(/\s*\(.*\)$/, '')

export function Invoices({ onSettings }: { onSettings?: () => void }) {
  const [d, setD] = useState<List | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const [busy, setBusy] = useState<string | null>(null)
  const load = useCallback(() => {
    api<List>('/api/invoices').then(x => { setD(x); setErr(null) }).catch(e => setErr(e instanceof Error ? e.message : String(e)))
  }, [])
  useEffect(() => { load() }, [load])

  async function make(orderId: string) {
    setBusy(orderId)
    try {
      const r = await api<{ invoice: Invoice; created: boolean }>('/api/invoices', { order_id: orderId })
      toast.success(`Invoice ${r.invoice.number} made for ${orderId}. It is not sent: print or download it.`)
      load()
    } catch (e) { toast.error(e instanceof Error ? e.message : String(e)) }
    finally { setBusy(null) }
  }

  async function html(inv: Invoice, how: 'print' | 'download') {
    try {
      const res = await fetch(`${API}/api/invoices/${encodeURIComponent(inv.number)}.html${how === 'download' ? '?download=1' : ''}`,
        { headers: authHeaders() })
      if (!res.ok) throw new Error(`Error ${res.status}`)
      const url = URL.createObjectURL(new Blob([await res.text()], { type: 'text/html' }))
      if (how === 'download') {
        const a = document.createElement('a')
        a.href = url; a.download = `invoice-${inv.number}.html`; a.click()
      } else {
        const w = window.open(url, '_blank')
        if (w) w.addEventListener('load', () => w.print(), { once: true })
        else toast.error('The browser blocked the new window. Allow pop-ups, or use Download.')
      }
      setTimeout(() => URL.revokeObjectURL(url), 60_000)
    } catch (e) { toast.error(e instanceof Error ? e.message : String(e)) }
  }

  async function pdf(inv: Invoice) {
    setBusy(inv.number)
    try {
      const res = await fetch(`${API}/api/invoices/${encodeURIComponent(inv.number)}.pdf`, { headers: authHeaders() })
      if (!res.ok) throw new Error(res.status === 404 ? 'Error 404: the server may be older than this page' : `Error ${res.status}`)
      const url = URL.createObjectURL(await res.blob())
      const a = document.createElement('a')
      a.href = url; a.download = `invoice-${inv.number}.pdf`; a.click()
      setTimeout(() => URL.revokeObjectURL(url), 60_000)
    } catch (e) { toast.error(e instanceof Error ? e.message : String(e)) }
    finally { setBusy(null) }
  }

  if (err && !d) return <Panel className="p-4 text-[13px] text-act-text">Couldn't load the invoices: {err}</Panel>
  if (!d) return null
  return (
    <Panel aria-label="Invoices" className="flex max-h-[50vh] shrink-0 flex-col gap-3 overflow-y-auto p-4 scroll-thin">
      <div className="flex flex-wrap items-baseline gap-2">
        <h1 className="mr-1 text-[20px] font-extrabold tracking-[-0.3px]">Invoices</h1>
        <span className="text-[13px] text-muted-ink">For delivered orders, VAT (PVN) {Math.round(d.vat_rate * 100)}%. Never sent automatically: you print or download them.</span>
      </div>
      {d.missing.length > 0 && (
        <p className="rounded-[12px] bg-watch-tint p-3 text-[13px] text-watch-text">
          Before the first invoice, add your company's {d.missing.join(', ')} in Settings.
          {onSettings && <button className="ml-2 font-extrabold underline" onClick={onSettings}>Open Settings</button>}
        </p>
      )}
      <section aria-label="Delivered orders without an invoice">
        <h2 className="text-[15px] font-extrabold">Delivered, no invoice yet</h2>
        {d.ready.length === 0 ? <p className="mt-1 text-[13px] text-muted-ink">Every delivered order has an invoice.</p> : (
          <ul className="mt-1.5 flex flex-col gap-1.5">
            {d.ready.slice(0, 20).map(o => (
              <li key={o.order_id} className="flex flex-wrap items-center gap-x-3 gap-y-1 rounded-[12px] bg-chip px-3 py-2 text-[14px]">
                <b>{o.order_id}</b>
                <span className="min-w-0 flex-1">{place(o.pickup)} → {place(o.dropoff)}, {o.weight.toLocaleString()} kg
                  <span className="text-muted-ink"> · {o.customer || 'no customer'} · {o.price_eur != null ? `${net(o.price_eur, 2)}, VAT added on the invoice` : 'no price'}</span></span>
                {o.sample && <SampleTag />}
                <Btn size="sm" disabled={busy === o.order_id || d.missing.length > 0 || o.price_eur == null} onClick={() => make(o.order_id)}>
                  <FileText className="size-4" />{busy === o.order_id ? 'Making…' : 'Make invoice'}</Btn>
              </li>
            ))}
          </ul>
        )}
      </section>
      {d.invoices.length > 0 && (
        <section aria-label="Invoices made">
          <h2 className="text-[15px] font-extrabold">Made</h2>
          <div className="scroll-thin overflow-x-auto">
            <table className="mt-1 w-full min-w-[720px] text-left text-[13px]">
              <thead className="text-muted-ink">
                <tr><th className="py-1">Number</th><th className="py-1">Order</th><th className="py-1">Customer</th><th className="py-1">Date</th>
                  <th className="py-1 text-right">Before VAT</th><th className="py-1 text-right">VAT</th><th className="py-1 text-right">Total</th>
                  <th className="py-1"><span className="sr-only">Actions</span></th></tr>
              </thead>
              <tbody>
                {d.invoices.map(inv => (
                  <tr key={inv.number} className="border-t border-line">
                    <td className="py-1.5 font-bold">{inv.number}</td><td className="py-1.5">{inv.order_id}{inv.sample && <> <SampleTag /></>}</td>
                    <td className="py-1.5">{inv.buyer.name}</td><td className="py-1.5">{inv.issued}</td>
                    <td className="py-1.5 text-right tabular-nums">{eur(inv.net, 2)}</td>
                    <td className="py-1.5 text-right tabular-nums">{eur(inv.vat, 2)}</td>
                    <td className="py-1.5 text-right font-bold tabular-nums">{eur(inv.total, 2)}</td>
                    <td className="py-1.5">
                      <div className="flex justify-end gap-1.5">
                        <Btn size="sm" onClick={() => html(inv, 'print')} aria-label={`Print invoice ${inv.number}`}><Printer className="size-4" />Print</Btn>
                        <Btn size="sm" disabled={busy === inv.number} onClick={() => pdf(inv)} aria-label={`Download invoice ${inv.number} as PDF`}>
                          <FileDown className="size-4" />{busy === inv.number ? 'Making PDF…' : 'Download PDF'}</Btn>
                        <Btn size="sm" onClick={() => html(inv, 'download')} aria-label={`Download invoice ${inv.number} as HTML`}><Download className="size-4" />HTML</Btn>
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}
    </Panel>
  )
}
