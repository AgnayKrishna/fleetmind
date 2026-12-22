// Delivery photos on an order (company admin and dispatchers). GET /api/orders/{id}/photos/{photo id}?link=1 needs the
// sign-in and answers with a link that opens the photo in the bucket for 5 minutes, or with the photo itself when it is
// on the server's disk (shown from a blob URL).
import { useEffect, useState } from 'react'
import { Dialog, DialogContent, DialogDescription, DialogTitle } from '@/components/ui/dialog'
import { API, authHeaders } from '@/lib/api'

export interface PhotoMeta { id: string; kind: string; bytes: number; at: string; by: string }
/** src: the picture shown. open: the same photo for "full size", with a link that is still fresh. */
interface Shown { src: string; open: string }
type Problem = 'gone' | 'failed'

const NEW_LINKS_MS = 4 * 60_000      // before the 5 minutes are over
const PROBLEM: Record<Problem, string> = {
  gone: 'This photo is no longer on the server.',
  failed: "This photo can't be opened now. Close this window and try again.",
}

export function OrderPhotos({ orderId, photos, onClose }: { orderId: string; photos: PhotoMeta[]; onClose: () => void }) {
  const [shown, setShown] = useState<Record<string, Shown | Problem>>({})
  const ids = photos.map(p => p.id).join(' ')      // text: the list is a new object at every refresh of the page's data
  useEffect(() => {
    let live = true
    const blobs = new Set<string>(), made: string[] = [], all = ids.split(' ')
    const load = async (id: string) => {
      let now: string | null = null, problem: Problem = 'failed'
      try {
        const r = await fetch(`${API}/api/orders/${encodeURIComponent(orderId)}/photos/${id}?link=1`, { headers: authHeaders() })
        if (r.status === 404) problem = 'gone'
        else if (r.ok && r.headers.get('content-type')?.startsWith('application/json')) now = (await r.json() as { url: string }).url
        else if (r.ok) {
          const b = await r.blob()
          if (live) { now = URL.createObjectURL(b); blobs.add(id); made.push(now) }
        }
      } catch { /* failed */ }
      if (!live) return
      setShown(x => {
        const old = x[id]
        if (typeof old !== 'object') return { ...x, [id]: now ? { src: now, open: now } : problem }
        return now ? { ...x, [id]: { src: old.src, open: now } } : x         // a new link: the picture itself stays
      })
    }
    all.forEach(load)
    const timer = window.setInterval(() => all.forEach(id => { if (!blobs.has(id)) load(id) }), NEW_LINKS_MS)
    return () => { live = false; window.clearInterval(timer); made.forEach(u => URL.revokeObjectURL(u)); setShown({}) }
  }, [orderId, ids])

  return (
    <Dialog open onOpenChange={o => { if (!o) onClose() }}>
      <DialogContent className="glass max-h-[92vh] max-w-[760px] overflow-y-auto rounded-[22px] border-0 p-6 text-ink sm:max-w-[760px]">
        <DialogTitle className="text-[20px] font-extrabold tracking-[-0.3px]">Delivery photos · {orderId}</DialogTitle>
        <DialogDescription className="text-[13px] text-muted-ink">Taken by the driver on delivery. Only the company admin and dispatchers see them.</DialogDescription>
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          {photos.map((p, i) => {
            const s = shown[p.id]
            return (
              <figure key={p.id} className="overflow-hidden rounded-[14px] bg-chip">
                {typeof s === 'object' ? (
                  <a href={s.open} target="_blank" rel="noreferrer" title="Open full size">
                    <img src={s.src} referrerPolicy="no-referrer" alt={`Delivery photo ${i + 1} of ${orderId}`} className="aspect-[4/3] w-full object-cover"
                      onError={() => setShown(x => ({ ...x, [p.id]: 'failed' }))} />
                  </a>
                ) : (
                  <div className="grid aspect-[4/3] place-items-center p-4 text-center text-[13px] text-muted-ink">{s ? PROBLEM[s] : 'Loading…'}</div>
                )}
                <figcaption className="px-3 py-2 text-[12px] text-muted-ink">{p.by}, {p.at.slice(-5)} · {Math.round(p.bytes / 1000)} kB</figcaption>
              </figure>
            )
          })}
        </div>
      </DialogContent>
    </Dialog>
  )
}
