// Delivery photos on an order (company admin and dispatchers). The images need the sign-in, so each one is fetched
// with the session and shown from a blob URL. GET /api/orders/{id}/photos/{photo id}
import { useEffect, useState } from 'react'
import { Dialog, DialogContent, DialogDescription, DialogTitle } from '@/components/ui/dialog'
import { API, authHeaders } from '@/lib/api'

export interface PhotoMeta { id: string; kind: string; bytes: number; at: string; by: string }

export function OrderPhotos({ orderId, photos, onClose }: { orderId: string; photos: PhotoMeta[]; onClose: () => void }) {
  const [urls, setUrls] = useState<Record<string, string | null>>({})
  useEffect(() => {
    let live = true
    const made: string[] = []
    for (const p of photos) {
      fetch(`${API}/api/orders/${encodeURIComponent(orderId)}/photos/${p.id}`, { headers: authHeaders() })
        .then(r => (r.ok ? r.blob() : Promise.reject(new Error(String(r.status)))))
        .then(b => { const u = URL.createObjectURL(b); made.push(u); if (live) setUrls(x => ({ ...x, [p.id]: u })) })
        .catch(() => { if (live) setUrls(x => ({ ...x, [p.id]: null })) })
    }
    return () => { live = false; made.forEach(u => URL.revokeObjectURL(u)) }
  }, [orderId, photos])

  return (
    <Dialog open onOpenChange={o => { if (!o) onClose() }}>
      <DialogContent className="glass max-h-[92vh] max-w-[760px] overflow-y-auto rounded-[22px] border-0 p-6 text-ink sm:max-w-[760px]">
        <DialogTitle className="text-[20px] font-extrabold tracking-[-0.3px]">Delivery photos · {orderId}</DialogTitle>
        <DialogDescription className="text-[13px] text-muted-ink">Taken by the driver on delivery. Only the company admin and dispatchers see them.</DialogDescription>
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          {photos.map((p, i) => (
            <figure key={p.id} className="overflow-hidden rounded-[14px] bg-chip">
              {urls[p.id] ? (
                <a href={urls[p.id]!} target="_blank" rel="noreferrer" title="Open full size">
                  <img src={urls[p.id]!} alt={`Delivery photo ${i + 1} of ${orderId}`} className="aspect-[4/3] w-full object-cover" />
                </a>
              ) : (
                <div className="grid aspect-[4/3] place-items-center p-4 text-center text-[13px] text-muted-ink">
                  {urls[p.id] === null ? 'This photo is no longer on the server (on Render, the disk is wiped on redeploy).' : 'Loading…'}
                </div>
              )}
              <figcaption className="px-3 py-2 text-[12px] text-muted-ink">{p.by}, {p.at.slice(-5)} · {Math.round(p.bytes / 1000)} kB</figcaption>
            </figure>
          ))}
        </div>
      </DialogContent>
    </Dialog>
  )
}
