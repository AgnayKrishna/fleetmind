// What waits on the driver's phone: actions without signal, and photos the server doesn't have yet. No imports, so
// tests/test_photos.py can run it in Node.

export interface Proof { receiver: string; signed: boolean; photos: number; damaged: boolean; note: string }
export interface Pending { action: 'arrived' | 'loaded' | 'delivered' | 'break' | 'photos' | 'problem'; proof?: Proof; at: number
  job?: string; photos?: string[]     // delivery photos not sent yet (JPEG base64), for that order
  tryAt?: number                      // the photo store was down: not before this time
  id?: string; note?: string; vehicle?: string       // a problem report; with its id the server counts it once
  user?: string }                     // whose it is: another driver on this phone must not send it as their own
/** later = the server answered, but couldn't save it now. No signal throws instead. */
export type PhotoResult = 'sent' | 'refused' | 'later'

const QUEUE_KEY = 'fmDriverQueue'
const RETRY_MS = 60_000               // each try sends the whole photo again

export function readQueue(): Pending[] {
  try { return JSON.parse(localStorage.getItem(QUEUE_KEY) || '[]') } catch { return [] }
}

/** Returns how many photos had to be left out because the phone's storage is full; the actions stay. */
export function writeQueue(q: Pending[]): number {
  for (let lost = 0; ; lost++) {
    try { localStorage.setItem(QUEUE_KEY, JSON.stringify(q)); return lost } catch {
      const i = q.map(p => !!p.photos?.length).lastIndexOf(true)
      if (i < 0) return lost                              // storage is blocked altogether
      q = q.map((p, n) => (n === i ? { ...p, photos: p.photos!.slice(0, -1) } : p))
    }
  }
}

/** Is this report really in the phone's storage? It can be full or blocked. */
export const isKept = (id: string) => readQueue().some(p => p.id === id)

/** Where a waiting action goes, and what it says. */
export const requestOf = (p: Pending): [string, object] => p.action === 'problem'
  ? ['/api/driver/problem', { note: p.note ?? '', id: p.id, vehicle: p.vehicle }]
  : ['/api/driver/action', { action: p.action, proof: p.proof }]

/** An answer that says nothing about the action itself (signed out, too busy, being updated): it stays and is sent later. */
export const tryLater = (status: number) => [401, 408, 429, 502, 503, 504].includes(status)

const KEEP_MS = 7 * 24 * 3600_000      // another driver's work waits this long for them to sign in again

/** What this user may send, and what stays for the others (not forever). Without a name: from before names were kept. */
export function splitQueue(q: Pending[], user: string, now: number) {
  const own = (p: Pending) => !p.user || p.user === user
  return { mine: q.filter(own), others: q.filter(p => !own(p) && now - p.at < KEEP_MS) }
}

export const unsentPhotos = (q: Pending[]) => q.reduce((n, p) => n + (p.photos?.length ?? 0), 0)

/** Send what waits, oldest first; returns what still waits. photo and act throw when there is no signal. A photo that
 *  can't be saved never holds up the action it came with. force: also photos whose next try isn't due yet. */
export async function sendQueue(q: Pending[], photo: (b64: string, job?: string) => Promise<PhotoResult>,
  act: (p: Pending) => Promise<void>, now: number, force = false): Promise<Pending[]> {
  const left: Pending[] = []
  for (const p of q) {
    if (!force && p.tryAt && p.tryAt > now) { left.push(p); continue }
    const held: string[] = []
    let rest = p.photos ?? []
    try {
      while (rest.length) {
        if (await photo(rest[0], p.job) === 'later') held.push(rest[0])
        rest = rest.slice(1)
      }
      if (p.action !== 'photos') await act(p)
      if (held.length) left.push({ action: 'photos', at: p.at, job: p.job, photos: held, tryAt: now + RETRY_MS, ...(p.user && { user: p.user }) })
    } catch {
      left.push({ ...p, photos: [...held, ...rest] })
    }
  }
  return left
}
