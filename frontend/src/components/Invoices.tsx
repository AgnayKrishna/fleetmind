// Invoices (company admin): make an invoice for a delivered order, then print it or download it. Company details
// come from Settings, VAT is Latvian 21%, numbers run on per company. Nothing is ever sent to the customer.
// GET /api/invoices, POST /api/invoices, GET /api/invoices/{number}.html, GET /api/invoices/{number}.pdf
import { useCallback, useEffect, useState } from 'react'
import { Download, FileDown, FileText, Printer } from 'lucide-react'
import { toast } from 'sonner'
import { date, num, t, tr } from '@/i18n'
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
      toast.success(t.orders.invoiceMade(r.invoice.number, orderId))
      load()
    } catch (e) { toast.error(e instanceof Error ? e.message : String(e)) }
    finally { setBusy(null) }
  }

  async function html(inv: Invoice, how: 'print' | 'download') {
    try {
      const res = await fetch(`${API}/api/invoices/${encodeURIComponent(inv.number)}.html${how === 'download' ? '?download=1' : ''}`,
        { headers: authHeaders() })
      if (!res.ok) throw new Error(t.common.error(res.status))
      const url = URL.createObjectURL(new Blob([await res.text()], { type: 'text/html' }))
      if (how === 'download') {
        const a = document.createElement('a')
        a.href = url; a.download = `invoice-${inv.number}.html`; a.click()
      } else {
        const w = window.open(url, '_blank')
        if (w) w.addEventListener('load', () => w.print(), { once: true })
        else toast.error(t.orders.popupBlocked)
      }
      setTimeout(() => URL.revokeObjectURL(url), 60_000)
    } catch (e) { toast.error(e instanceof Error ? e.message : String(e)) }
  }

  async function pdf(inv: Invoice) {
    setBusy(inv.number)
    try {
      const res = await fetch(`${API}/api/invoices/${encodeURIComponent(inv.number)}.pdf`, { headers: authHeaders() })
      if (!res.ok) throw new Error(res.status === 404 ? t.orders.olderServer : t.common.error(res.status))
      const url = URL.createObjectURL(await res.blob())
      const a = document.createElement('a')
      a.href = url; a.download = `invoice-${inv.number}.pdf`; a.click()
      setTimeout(() => URL.revokeObjectURL(url), 60_000)
    } catch (e) { toast.error(e instanceof Error ? e.message : String(e)) }
    finally { setBusy(null) }
  }

  if (err && !d) return <Panel className="p-4 text-[13px] text-act-text">{t.orders.invoicesFailed(err)}</Panel>
  if (!d) return null
  return (
    <Panel aria-label={t.orders.invoices} className="flex max-h-[50vh] shrink-0 flex-col gap-3 overflow-y-auto p-4 scroll-thin">
      <div className="flex flex-wrap items-baseline gap-2">
        <h1 className="mr-1 text-[20px] font-extrabold tracking-[-0.3px]">{t.orders.invoices}</h1>
        <span className="text-[13px] text-muted-ink">{t.orders.invoicesHelp(Math.round(d.vat_rate * 100))}</span>
      </div>
      {d.missing.length > 0 && (
        <p className="rounded-[12px] bg-watch-tint p-3 text-[13px] text-watch-text">
          {t.orders.missingDetails(d.missing.map(x => tr(x)).join(', '))}
          {onSettings && <button className="ml-2 font-extrabold underline" onClick={onSettings}>{t.orders.openSettings}</button>}
        </p>
      )}
      <section aria-label={t.orders.noInvoiceYet}>
        <h2 className="text-[15px] font-extrabold">{t.orders.noInvoiceYet}</h2>
        {d.ready.length === 0 ? <p className="mt-1 text-[13px] text-muted-ink">{t.orders.allInvoiced}</p> : (
          <ul className="mt-1.5 flex flex-col gap-1.5">
            {d.ready.slice(0, 20).map(o => (
              <li key={o.order_id} className="flex flex-wrap items-center gap-x-3 gap-y-1 rounded-[12px] bg-chip px-3 py-2 text-[14px]">
                <b>{o.order_id}</b>
                <span className="min-w-0 flex-1">{place(o.pickup)} → {place(o.dropoff)}, {num(o.weight)} {t.common.kg}
                  <span className="text-muted-ink"> · {o.customer || t.orders.noCustomer} · {o.price_eur != null ? t.orders.vatAdded(net(o.price_eur, 2)) : t.orders.noPrice}</span></span>
                {o.sample && <SampleTag />}
                <Btn size="sm" disabled={busy === o.order_id || d.missing.length > 0 || o.price_eur == null} onClick={() => make(o.order_id)}>
                  <FileText className="size-4" />{busy === o.order_id ? t.orders.making : t.orders.makeInvoice}</Btn>
              </li>
            ))}
          </ul>
        )}
      </section>
      {d.invoices.length > 0 && (
        <section aria-label={t.orders.invoicesMade}>
          <h2 className="text-[15px] font-extrabold">{t.orders.made}</h2>
          <div className="scroll-thin overflow-x-auto">
            <table className="mt-1 w-full min-w-[720px] text-left text-[13px]">
              <thead className="text-muted-ink">
                <tr><th className="py-1">{t.orders.number}</th><th className="py-1">{t.orders.order}</th><th className="py-1">{t.orders.customer}</th><th className="py-1">{t.orders.date}</th>
                  <th className="py-1 text-right">{t.orders.beforeVat}</th><th className="py-1 text-right">{t.orders.vat}</th><th className="py-1 text-right">{t.orders.total}</th>
                  <th className="py-1"><span className="sr-only">{t.orders.actions}</span></th></tr>
              </thead>
              <tbody>
                {d.invoices.map(inv => (
                  <tr key={inv.number} className="border-t border-line">
                    <td className="py-1.5 font-bold">{inv.number}</td><td className="py-1.5">{inv.order_id}{inv.sample && <> <SampleTag /></>}</td>
                    <td className="py-1.5">{inv.buyer.name}</td><td className="py-1.5">{date(inv.issued)}</td>
                    <td className="py-1.5 text-right tabular-nums">{eur(inv.net, 2)}</td>
                    <td className="py-1.5 text-right tabular-nums">{eur(inv.vat, 2)}</td>
                    <td className="py-1.5 text-right font-bold tabular-nums">{eur(inv.total, 2)}</td>
                    <td className="py-1.5">
                      <div className="flex justify-end gap-1.5">
                        <Btn size="sm" onClick={() => html(inv, 'print')} aria-label={t.orders.printInvoice(inv.number)}><Printer className="size-4" />{t.orders.print}</Btn>
                        <Btn size="sm" disabled={busy === inv.number} onClick={() => pdf(inv)} aria-label={t.orders.downloadAsPdf(inv.number)}>
                          <FileDown className="size-4" />{busy === inv.number ? t.orders.makingPdf : t.orders.downloadPdf}</Btn>
                        <Btn size="sm" onClick={() => html(inv, 'download')} aria-label={t.orders.downloadAsHtml(inv.number)}><Download className="size-4" />HTML</Btn>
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
