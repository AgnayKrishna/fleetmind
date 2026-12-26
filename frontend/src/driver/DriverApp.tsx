// Driver phone page (design/reference/driver.reference.html), opened from a Telegram link, no install.
// Today: driving time left with break warning, current job (amber outline) with Navigate and the one
// button that fits the job state, later stops, Report a problem, Start break, LV / RU / EN.
// Delivery: photos, receiver, signature, damaged or missing, big amber Delivered. Works offline: actions
// wait on the phone and send when there is signal. The server checks the job state again every time.
import { useCallback, useEffect, useRef, useState, type ReactNode } from 'react'
import { Camera, ChevronLeft, Navigation, WifiOff } from 'lucide-react'
import { LOCALE, tr, useLang, type Lang } from '@/i18n'
import { Toaster } from '@/components/ui/sonner'
import { toast } from 'sonner'
import { api, ApiError, logout, logoutAll, me, onLoginRequired, setLanguage } from '@/lib/api'
import type { DriverHours, Gps, User } from '@/lib/types'
import { PasswordForm } from '@/components/ChangePassword'
import { LangSwitch } from '@/components/fm'
import { Login } from '@/components/Login'
import { cn } from '@/lib/utils'
import { isKept, readQueue, requestOf, sendQueue, splitQueue, tryLater, unsentPhotos, writeQueue, type Pending, type PhotoResult, type Proof } from './queue'
import { STRINGS } from './i18n'
import { TelegramCard } from './TelegramCard'

interface DriverView {
  vehicle: { id: string; label: string; driver: string; status: string; energy_pct: number | null; unit: 'L' | 'kWh'; range_km: number | null
    gps?: Gps | null
    health: number; fault: string | null; drive_today_h: number; hours_left_h: number; since_break_h: number }
  job: { id: string; cargo: string; weight: number; priority: string; status: string; pickup: string; dropoff: string; deadline: string; hazmat: boolean } | null
  next_stop: { action: string; name: string; lat: number; lon: number } | null
  trip: { destination: string; remaining_km: number; eta: string; deadline?: string; on_time?: boolean; late_min?: number } | null
  allowed: { arrived: boolean; loaded: boolean; delivered: boolean; break: boolean }
  messages: { id: number; from: string; text: string; t: string }[]
  clock: string
  mode?: 'simulation' | 'live'
  hours?: DriverHours
}

/** " (+2 d)" when the weekly rest is due on a later sim day than now ("Day 3 14:00" vs "Day 1 06:20"). */
function dayDiff(dueBy: number, clock: string, t: typeof STRINGS.en) {
  const today = Number(/^Day (\d+)/.exec(clock)?.[1] ?? 0)
  const due = Math.floor(dueBy / 1440) + 1
  return due > today ? ` (+${due - today} ${t.dayUnit})` : ''
}

/** A photo on the delivery screen. waiting: no signal; failed: the server couldn't save it now; refused: it doesn't take it. */
interface Shot { url: string; b64: string; state: 'sending' | 'sent' | 'waiting' | 'failed' | 'refused' }
const notSent = (s: Shot) => s.state === 'failed' || s.state === 'refused'

const DAY_H = 9
const BREAK_AFTER_H = 4.5

/** Shrink a camera photo to at most 1600 px as JPEG (also turns iPhone HEIC into JPEG). Returns base64 without the prefix. */
async function shrink(f: File): Promise<string> {
  const url = URL.createObjectURL(f)
  try {
    const img = await new Promise<HTMLImageElement>((ok, bad) => { const i = new Image(); i.onload = () => ok(i); i.onerror = bad; i.src = url })
    const scale = Math.min(1, 1600 / Math.max(img.naturalWidth, img.naturalHeight))
    const c = document.createElement('canvas')
    c.width = Math.round(img.naturalWidth * scale)
    c.height = Math.round(img.naturalHeight * scale)
    c.getContext('2d')!.drawImage(img, 0, 0, c.width, c.height)
    return c.toDataURL('image/jpeg', 0.8).split(',')[1]
  } finally { URL.revokeObjectURL(url) }
}

/** Send one photo; throws on no signal. */
async function sendPhoto(b64: string, job?: string): Promise<PhotoResult> {
  try { await api('/api/driver/photo', { content_b64: b64, job_id: job ?? null }); return 'sent' }
  catch (e) {
    if (!(e instanceof ApiError)) throw e
    if (e.status >= 500 || [401, 408, 429].includes(e.status)) return 'later'      // nothing wrong with the photo
    toast.error(e.message)
    return 'refused'
  }
}

const place = (n: string) => n.replace(/\s*\(.*\)$/, '')
const hm = (h: number, t: typeof STRINGS.en) => `${Math.floor(h)} ${t.hoursUnit} ${String(Math.round((h % 1) * 60)).padStart(2, '0')}`

export default function DriverApp() {
  const [user, setUser] = useState<User | null>(null)
  const [booting, setBooting] = useState(true)
  const lang = useLang()
  const t = STRINGS[lang]
  const [d, setD] = useState<DriverView | null>(null)
  const [offline, setOffline] = useState(false)
  const [stored, setQueue] = useState<Pending[]>(readQueue)
  const username = user?.username ?? ''
  const queue = stored.filter(p => !p.user || p.user === username)        // not another driver's on the same phone
  const [screen, setScreen] = useState<'today' | 'delivery'>('today')
  const [busy, setBusy] = useState(false)
  const [problem, setProblem] = useState<string | null>(null)   // null = form closed
  const [askLogoutAll, setAskLogoutAll] = useState(false)
  const [askPassword, setAskPassword] = useState(false)
  const [telegram, setTelegram] = useState(false)
  const flushing = useRef(false)

  const setLang = async (l: Lang) => { if (await setLanguage(l, user) !== 'ok') toast.error(STRINGS[l].langNotSaved) }

  useEffect(() => {
    me().then(u => { setUser(u); setBooting(false) })
    return onLoginRequired(() => { setUser(null); setAskLogoutAll(false); setAskPassword(false); setTelegram(false) })
  }, [])

  const refresh = useCallback(async () => {
    try {
      setD(await api<DriverView>('/api/driver/me'))
      setOffline(false)
    } catch (e) {
      if (!(e instanceof ApiError)) setOffline(true)
    }
  }, [])

  // send what waited on the phone, oldest first; the server re-checks each one
  const flush = useCallback(async (force = false) => {
    if (flushing.current) return
    const q = readQueue()
    const { mine, others } = splitQueue(q, username, Date.now())
    if (!mine.length) return
    flushing.current = true
    try {
      const left = await sendQueue(mine, sendPhoto, async p => {
        try { await api(...requestOf(p)); toast.success(p.action === 'problem' ? t.reported : t.sent) }
        catch (e) { if (e instanceof ApiError && !tryLater(e.status)) toast.error(e.message); else throw e }      // refused: don't retry forever
      }, Date.now(), force)
      const all = [...others, ...left, ...readQueue().slice(q.length)]        // and what was added meanwhile
      writeQueue(all)
      setQueue(all)
      if (force && unsentPhotos(left)) toast.error(t.photoFailed)
    } finally { flushing.current = false }
    refresh()
  }, [refresh, username, t.sent, t.reported, t.photoFailed])

  function enqueue(p: Pending) {
    if (writeQueue([...readQueue(), { ...p, user: username }])) toast.error(t.photoLost)
    setQueue(readQueue())
  }

  useEffect(() => {
    if (!user || user.role !== 'driver' || user.must_change_password) return     // what waits on the phone keeps waiting
    refresh()
    flush()
    const timer = window.setInterval(() => { refresh(); flush() }, 3000)
    const online = () => { refresh(); flush() }
    window.addEventListener('online', online)
    return () => { window.clearInterval(timer); window.removeEventListener('online', online) }
  }, [user, refresh, flush])

  async function act(action: Pending['action'], proof?: Proof) {
    setBusy(true)
    try {
      await api('/api/driver/action', { action, proof })
      toast.success(t.sent)
      if (action === 'delivered') setScreen('today')
      refresh()
    } catch (e) {
      if (e instanceof ApiError) toast.error(e.message)
      else {
        enqueue({ action, proof, at: Date.now() })
        toast(t.savedOffline)
        if (action === 'delivered') setScreen('today')
      }
    } finally { setBusy(false) }
  }

  async function sendProblem() {
    setBusy(true)
    const report: Pending = { action: 'problem', at: Date.now(), id: `${Date.now()}-${Math.random().toString(36).slice(2)}`,
      note: (problem ?? '').trim(), vehicle: d?.vehicle.id }
    try {
      await api(...requestOf(report))
      toast.success(t.reported)
      setProblem(null)
      refresh()
    } catch (e) {
      if (e instanceof ApiError) toast.error(e.message)          // the text stays in the form
      else {
        enqueue(report)
        if (isKept(report.id!)) { setProblem(null); toast(t.reportWaits) }
        else toast.error(t.reportNotKept)
      }
    } finally { setBusy(false) }
  }

  async function signOutEverywhere() {
    setBusy(true)
    try { await logoutAll(); setAskLogoutAll(false); setUser(null) }
    catch (e) { toast.error(e instanceof ApiError ? e.message : t.signOutAllFailed) }
    finally { setBusy(false) }
  }

  if (booting) return null
  if (!user) return <Login onSignedIn={setUser} />
  if (user.role !== 'driver') {
    return (
      <Shell>
        <div className="m-4 rounded-[18px] bg-[var(--fm-solid)] p-5">
          <p className="text-[15px]">{t.notDriver}</p>
          <a href="index.html" className="mt-3 flex min-h-12 items-center justify-center rounded-[14px] bg-amber font-extrabold text-on-amber">{t.openDashboard}</a>
        </div>
      </Shell>
    )
  }

  const langBtn = <LangSwitch lang={lang} onChange={setLang} label={t.language} className="shrink-0" />

  if (user.must_change_password || askPassword) {
    const forced = !!user.must_change_password
    return (
      <Shell>
        <Header title={forced ? t.pw.forcedTitle : t.pw.title} sub="" right={langBtn} />
        <section className="mx-4 flex flex-col gap-3 rounded-[18px] bg-[var(--fm-solid)] p-4">
          <p className="text-[14px] text-[var(--fm-park-text)]">{forced ? t.pw.forcedHelp : t.pw.help}</p>
          <PasswordForm user={user} text={t.pw} onDone={u => { setUser(u); setAskPassword(false); toast.success(t.pw.done) }}
            onCancel={async () => { if (forced) { await logout(); setUser(null) } else setAskPassword(false) }} />
        </section>
      </Shell>
    )
  }

  if (!d) {
    return <Shell><Header title={t.loading} sub="" right={langBtn} />{offline && <OfflineNote t={t} queued={queue.length} />}</Shell>
  }

  const v = d.vehicle
  if (screen === 'delivery' && d.job) {
    return <Delivery key={d.job.id} d={d} t={t} busy={busy} offline={offline} onBack={() => setScreen('today')}
      onDelivered={proof => act('delivered', proof)} langBtn={langBtn}
      onUnsent={(photos, job) => enqueue({ action: 'photos', at: Date.now(), job, photos })} />
  }

  const date = new Date().toLocaleDateString(LOCALE[lang], { weekday: 'long', day: 'numeric', month: 'short' })
  const h = d.hours            // EU 561/2006 co-pilot from the server (older servers don't send it)
  const left = h ? h.drive_left_today_min / 60 : Math.max(0, v.hours_left_h)
  const dayH = h ? h.daily_limit_min / 60 : DAY_H
  const breakIn = h ? h.next_break.in_min / 60 : Math.max(0, BREAK_AFTER_H - v.since_break_h)
  const pending = (a: Pending['action']) => queue.some(q => q.action === a)
  const n = d.next_stop
  const j = d.job
  const mainBtn = d.allowed.delivered ? { label: t.handOver, run: () => setScreen('delivery') }
    : d.allowed.loaded ? { label: t.loaded, run: () => act('loaded') }
    : d.allowed.arrived ? { label: t.arrived, run: () => act('arrived') } : null

  const later: { what: string; note: string }[] = []
  if (j && ['assigned', 'loading'].includes(j.status) && v.status !== 'unloading') later.push({ what: `${t.deliverTo} ${place(j.dropoff)}`, note: `${t.arriveBy} ${tr(j.deadline)} · ${t.photosSignature}` })
  if (j || v.status === 'to_depot') later.push({ what: t.backToDepot, note: v.energy_pct != null && v.energy_pct < 20 ? t.fuelStop : '' })
  // where distances and times on this page come from
  const source = d.mode !== 'live' ? t.simulation : v.gps?.state === 'ok' ? t.liveGps
    : v.gps?.state === 'no_signal' ? `${t.noSignalSince} ${tr(v.gps.since ?? '')}` : t.noPosition

  return (
    <Shell>
      <Header title={`${t.today}, ${v.id}`} sub={`${date} · ${source}`} right={langBtn} />
      {offline && <OfflineNote t={t} queued={queue.length} />}
      {!offline && unsentPhotos(queue) > 0 && (
        <div role="status" className="mx-4 mb-3 flex items-center gap-3 rounded-[14px] bg-watch-tint px-3.5 py-2.5 text-[14px] font-bold text-watch-text">
          <span className="flex-1">{t.photosKept} ({unsentPhotos(queue)})</span>
          <button onClick={() => flush(true)} className="min-h-11 shrink-0 underline">{t.photoRetry}</button>
        </div>
      )}

      <section aria-label={t.drivingTime} className="mx-4 flex flex-col gap-2 rounded-[14px] bg-[var(--fm-solid)] px-3.5 py-3">
        <div className="flex justify-between gap-2 text-[14px]">
          <b>{hm(left, t)} {t.drivingLeft}{h?.extended_today ? ` · ${t.extendedDay}` : ''}</b>
          <span className={cn('text-right text-muted-ink', breakIn < 0.5 && 'font-bold text-watch-text')}>
            {v.status === 'break' ? t.onBreak
              : h && h.next_stop !== 'break' ? `${h.next_stop === 'daily_rest' ? t.dailyRestIn : t.weeklyRestIn} ${hm(h.stop_in_min / 60, t)}`
              : breakIn < 0.25 ? t.breakNow : `${t.breakDueIn} ${hm(breakIn, t)}`}
          </span>
        </div>
        <div className="h-2 overflow-hidden rounded bg-chip" aria-hidden="true">
          <div className="h-2" style={{ width: `${Math.min(100, (left / dayH) * 100)}%`, background: left < 1 ? 'var(--fm-watch)' : 'var(--fm-good)' }} />
        </div>
        {h && (
          <div className="flex justify-between gap-2 text-[13px] text-muted-ink">
            <span>{t.thisWeek}: <b className="text-ink">{hm(h.drive_left_week_min / 60, t)}</b> {t.left}</span>
            <span className="text-right">{t.weeklyRestBy} {h.weekly_rest.due_by_str.replace(/^Day \d+ /, '')
              }{dayDiff(h.weekly_rest.due_by, d.clock, t)}</span>
          </div>
        )}
        {h && h.level !== 'ok' && h.warning && (
          <p role="alert" className={cn('rounded-[10px] px-3 py-2 text-[14px] font-extrabold',
            h.level === 'soon' ? 'bg-watch-tint text-watch-text' : 'bg-act-tint text-act-text')}>
            {(t.hw[h.warning.code] ?? tr(h.warning.text)).replace('{t}', hm(h.warning.min / 60, t))}
          </p>
        )}
      </section>

      <article className="mx-4 mt-3 flex flex-col gap-2 rounded-[18px] bg-[var(--fm-solid)] p-4 shadow-[inset_0_0_0_2px_var(--fm-amber)]">
        {j ? <>
          <div className="flex flex-wrap gap-1.5">
            <span className="rounded-full bg-amber-tint px-2.5 py-1 text-[12px] font-extrabold text-amber-text">{t.now} · {j.id}</span>
            {j.priority === 'urgent' && <span className="rounded-full bg-act-tint px-2.5 py-1 text-[12px] font-extrabold text-act-text">{t.urgent}</span>}
            {j.hazmat && <span className="rounded-full bg-watch-tint px-2.5 py-1 text-[12px] font-extrabold text-watch-text">{t.hazmat}</span>}
          </div>
          <h2 className="text-[20px] leading-tight font-extrabold">{n ? `${tr(n.action)}: ${place(n.name)}` : `${place(j.pickup)} → ${place(j.dropoff)}`}</h2>
          <p className="text-[14px] leading-[1.5] text-[var(--fm-park-text)]">{j.cargo} · {j.weight.toLocaleString(LOCALE[lang])} {t.kg} · {place(j.pickup)} → {place(j.dropoff)}</p>
          {d.trip && (
            <p className="text-[14px]">
              <b>{tr(d.trip.eta)}</b> · {d.trip.remaining_km} {t.kmLeft}
              {d.trip.deadline && <> · {t.arriveBy} {tr(d.trip.deadline)} · <b className={d.trip.on_time === false ? 'text-act-text' : 'text-good-text'}>
                {d.trip.on_time === false ? `${d.trip.late_min} ${t.late}` : t.onTime}</b></>}
            </p>
          )}
          {v.gps?.at_stop && d.allowed.arrived && <p className="text-[14px] font-bold text-good-text">{t.atStop}</p>}
          {v.fault && <p className="text-[14px] font-bold text-act-text">{tr(v.fault)}</p>}
          <div className="mt-1 flex gap-2">
            {n && (
              <a href={`https://www.google.com/maps/dir/?api=1&destination=${n.lat},${n.lon}&travelmode=driving`} target="_blank" rel="noreferrer"
                className="flex min-h-[52px] flex-1 items-center justify-center gap-2 rounded-[14px] bg-ink text-[16px] font-extrabold text-[var(--fm-solid)]">
                <Navigation className="size-4" />{t.navigate}
              </a>
            )}
            {mainBtn && (
              <button onClick={mainBtn.run} disabled={busy || (mainBtn.label !== t.handOver && pending(d.allowed.loaded ? 'loaded' : 'arrived'))}
                className="min-h-[52px] flex-1 rounded-[14px] bg-amber px-2 text-[16px] font-extrabold text-on-amber disabled:opacity-50">
                {mainBtn.label}
              </button>
            )}
          </div>
        </> : <>
          <h2 className="text-[20px] font-extrabold">{t.noJob}</h2>
          <p className="text-[14px] text-[var(--fm-park-text)]">{t.noJobBody}</p>
        </>}
      </article>

      {later.length > 0 && <>
        <h3 className="px-5 pt-4 pb-1.5 text-[15px] font-extrabold">{t.later}</h3>
        <ul className="mx-4 overflow-hidden rounded-[16px] bg-[var(--fm-solid)]">
          {later.map(l => (
            <li key={l.what} className="border-b border-[color-mix(in_srgb,var(--fm-line)_50%,transparent)] px-3.5 py-3 last:border-0">
              <span className="text-[14px] font-bold">{l.what}</span>{l.note && <><br /><span className="text-[12px] text-muted-ink">{l.note}</span></>}
            </li>
          ))}
        </ul>
      </>}

      {d.messages.length > 0 && <>
        <h3 className="px-5 pt-4 pb-1.5 text-[15px] font-extrabold">{t.fromDispatch}</h3>
        <ul className="mx-4 flex flex-col gap-2">
          {d.messages.slice().reverse().map(m => (
            <li key={m.id} className="rounded-[14px] bg-[var(--fm-solid)] p-3 text-[14px]">
              <div className="flex justify-between text-[12px] text-muted-ink"><b className="text-ink">{tr(m.from)}</b>{m.t.slice(-5)}</div>{m.text}
            </li>
          ))}
        </ul>
      </>}

      <div className="flex-1" />
      {pending('problem') && <p role="status" className="mx-4 mt-4 rounded-[14px] bg-watch-tint px-3.5 py-2.5 text-[14px] font-bold text-watch-text">{t.reportWaits}</p>}
      {problem !== null ? (
        <form className="mx-4 mt-4 flex flex-col gap-2 rounded-[16px] bg-[var(--fm-solid)] p-3" onSubmit={e => { e.preventDefault(); sendProblem() }}>
          <label className="text-[14px] font-bold">{t.whatsWrong}
            <textarea value={problem} onChange={e => setProblem(e.target.value)} rows={3} maxLength={300} autoFocus
              className="mt-1 w-full rounded-[12px] border border-line bg-chip p-2.5 text-[16px] font-normal outline-none focus-visible:border-amber" />
          </label>
          <div className="flex gap-2">
            <button type="button" onClick={() => setProblem(null)} className="min-h-[50px] flex-1 rounded-[14px] border border-line font-bold">{t.cancel}</button>
            <button type="submit" disabled={busy} className="min-h-[50px] flex-1 rounded-[14px] bg-act font-extrabold text-white dark:text-on-amber disabled:opacity-50">{t.send}</button>
          </div>
        </form>
      ) : (
        <div className="flex gap-2 px-4 pt-3 pb-7">
          <button onClick={() => setProblem('')} disabled={v.status === 'broken' || pending('problem')}
            className="min-h-[50px] flex-1 rounded-[14px] border-2 border-act bg-[var(--fm-solid)] px-2 py-1.5 text-[15px] font-extrabold text-act-text disabled:border-line disabled:text-muted-ink">
            {v.status === 'broken' ? t.reported : t.report}
          </button>
          <button onClick={() => act('break')} disabled={busy || !d.allowed.break || pending('break')}
            className="min-h-[50px] flex-1 rounded-[14px] border border-line bg-[var(--fm-solid)] text-[15px] font-bold disabled:opacity-50">
            {v.status === 'break' ? t.onBreak : t.startBreak}
          </button>
        </div>
      )}
      {telegram ? <TelegramCard t={t} lang={lang} onClose={() => setTelegram(false)} /> : askLogoutAll ? (
        <div role="group" aria-label={t.signOutAll} className="mx-4 mb-6 flex flex-col gap-2 rounded-[16px] bg-[var(--fm-solid)] p-3">
          <p className="text-[14px] font-bold">{t.signOutAllAsk}</p>
          <div className="flex gap-2">
            <button onClick={() => setAskLogoutAll(false)} disabled={busy} className="min-h-[50px] flex-1 rounded-[14px] border border-line font-bold">{t.cancel}</button>
            <button onClick={signOutEverywhere} disabled={busy} className="min-h-[50px] flex-1 rounded-[14px] bg-ink px-2 font-extrabold text-[var(--fm-solid)] disabled:opacity-50">{t.signOutAll}</button>
          </div>
        </div>
      ) : (
        <div className="mx-auto mb-4 flex flex-wrap justify-center gap-x-5 text-[13px] font-bold text-muted-ink">
          <button onClick={() => setTelegram(true)} className="min-h-11 underline">Telegram</button>
          <button onClick={async () => { await logout(); setUser(null) }} className="min-h-11 underline">{t.signOut}</button>
          <button onClick={() => setAskPassword(true)} className="min-h-11 underline">{t.pw.title}</button>
          <button onClick={() => setAskLogoutAll(true)} className="min-h-11 underline">{t.signOutAll}</button>
        </div>
      )}
    </Shell>
  )
}

// Page behind the cards: a touch darker than the white cards in light mode. In dark mode the 4 % ink mix
// came out the same as the card colour (#1E1F22), so the cards vanished; plain --fm-bg keeps them visible.
const PAGE = 'mx-auto flex min-h-full max-w-[480px] flex-col bg-[color-mix(in_srgb,var(--fm-ink)_4%,var(--fm-bg))] '
  + 'dark:bg-[var(--fm-bg)] pt-[max(12px,env(safe-area-inset-top))] text-ink'

function Shell({ children }: { children: ReactNode }) {
  return (
    <main className={PAGE}>
      {children}
      <Toaster position="top-center" />
    </main>
  )
}

function Header({ title, sub, right }: { title: string; sub: string; right?: ReactNode }) {
  return (
    <header className="flex items-center justify-between gap-3 px-5 pt-2 pb-3">
      <div className="min-w-0">
        {sub && <div className="text-[13px] font-bold text-muted-ink first-letter:uppercase">{sub}</div>}
        <h1 className="text-[24px] leading-tight font-extrabold tracking-[-0.3px]">{title}</h1>
      </div>
      {right}
    </header>
  )
}

function OfflineNote({ t, queued }: { t: typeof STRINGS.en; queued: number }) {
  return (
    <div role="status" className="mx-4 mb-3 flex items-center gap-2 rounded-[14px] bg-[#18191C] px-3.5 py-2.5 text-[14px] font-bold text-[#F1EFEA]">
      <WifiOff className="size-4 shrink-0" />{t.offline}{queued > 0 && ` · ${queued} ${t.waiting}`}
    </div>
  )
}

function Delivery({ d, t, busy, offline, onBack, onDelivered, onUnsent, langBtn }: {
  d: DriverView
  t: typeof STRINGS.en
  busy: boolean
  offline: boolean
  onBack: () => void
  onDelivered: (p: Proof) => void
  onUnsent: (photos: string[], job?: string) => void      // this screen closed: they go to the queue
  langBtn: ReactNode
}) {
  const [shots, setShots] = useState<Shot[]>([])
  const [receiver, setReceiver] = useState('')
  const [signed, setSigned] = useState(false)
  const [damaged, setDamaged] = useState(false)
  const [note, setNote] = useState('')
  const canvas = useRef<HTMLCanvasElement>(null)
  const drawing = useRef(false)
  const file = useRef<HTMLInputElement>(null)

  // Each photo is shrunk and sent straight away. One that isn't sent can be tapped to try again. When this screen closes
  // (Back, Delivered, signed out), the unsent ones go to the queue on the phone, also one that was still on its way.
  const [job] = useState(d.job?.id)
  const list = useRef<Shot[]>([])
  const open = useRef(true)
  const unsent = useRef(onUnsent)
  useEffect(() => { unsent.current = onUnsent })
  useEffect(() => {
    open.current = true
    return () => {
      open.current = false
      const left = list.current.filter(s => s.state === 'waiting' || s.state === 'failed').map(s => s.b64)
      if (left.length) unsent.current(left, job)
      list.current.forEach(s => URL.revokeObjectURL(s.url))
    }
  }, [job])
  const change = (fn: (s: Shot[]) => Shot[]) => { list.current = fn(list.current); setShots(list.current) }

  async function send({ url, b64 }: Shot) {
    const mark = (state: Shot['state']) => change(s => s.map(x => x.url === url ? { ...x, state } : x))
    if (open.current) mark('sending')
    let state: Shot['state']
    try { const r = await sendPhoto(b64, job); state = r === 'later' ? 'failed' : r } catch { state = 'waiting' }
    if (open.current) mark(state)
    else if (state === 'waiting' || state === 'failed') unsent.current([b64], job)
  }

  async function addPhotos(files: File[]) {
    const room = Math.max(0, 10 - list.current.length)
    for (const f of files.slice(0, room)) {
      let b64: string
      try { b64 = await shrink(f) } catch { toast.error(t.photoFailed); continue }
      const shot: Shot = { url: URL.createObjectURL(f), b64, state: 'sending' }
      if (open.current) change(s => [...s, shot])
      else URL.revokeObjectURL(shot.url)
      await send(shot)
    }
  }

  // signature pad: pointer events, scaled for sharp lines on high-DPI phones
  useEffect(() => {
    const c = canvas.current
    if (!c) return
    const r = c.getBoundingClientRect()
    const dpr = window.devicePixelRatio || 1
    c.width = r.width * dpr
    c.height = r.height * dpr
    const ctx = c.getContext('2d')!
    ctx.scale(dpr, dpr)
    ctx.lineWidth = 2.5
    ctx.lineCap = 'round'
    ctx.lineJoin = 'round'
    ctx.strokeStyle = getComputedStyle(document.documentElement).getPropertyValue('--fm-ink').trim() || '#18191C'
  }, [])
  const pos = (e: React.PointerEvent) => { const r = canvas.current!.getBoundingClientRect(); return [e.clientX - r.left, e.clientY - r.top] as const }
  const down = (e: React.PointerEvent) => {
    const ctx = canvas.current!.getContext('2d')!
    drawing.current = true
    canvas.current!.setPointerCapture(e.pointerId)
    const [x, y] = pos(e)
    ctx.beginPath()
    ctx.moveTo(x, y)
  }
  const move = (e: React.PointerEvent) => {
    if (!drawing.current) return
    const ctx = canvas.current!.getContext('2d')!
    const [x, y] = pos(e)
    ctx.lineTo(x, y)
    ctx.stroke()
    setSigned(true)
  }
  const clear = () => {
    const c = canvas.current!
    c.getContext('2d')!.clearRect(0, 0, c.width, c.height)
    setSigned(false)
  }

  const ready = receiver.trim().length > 0 && signed
  const j = d.job!
  return (
    <main className={PAGE}>
      <div className="flex items-center justify-between px-3">
        <button onClick={onBack} className="flex min-h-11 items-center gap-1 rounded-[12px] px-2 text-[15px] font-bold"><ChevronLeft className="size-5" />{t.back}</button>
        {langBtn}
      </div>
      <Header title={t.handOver} sub={`${place(j.dropoff)} · ${j.id}`} />
      {offline && <OfflineNote t={t} queued={0} />}
      <section className="mx-4 flex flex-col gap-3 rounded-[18px] bg-[var(--fm-solid)] p-4">
        <h2 className="text-[15px] font-extrabold">{t.photos}</h2>
        <div className="flex flex-wrap gap-2">
          {shots.map(s => (
            <figure key={s.url} className="relative">
              <img src={s.url} alt="" className={cn('size-24 rounded-[12px] object-cover', notSent(s) && 'opacity-40')} />
              <figcaption className={cn('absolute right-1 bottom-1 left-1 rounded-[6px] px-1 text-center text-[11px] leading-tight font-bold',
                s.state === 'sent' ? 'bg-good-tint text-good-text' : notSent(s) ? 'bg-act-tint text-act-text' : 'bg-watch-tint text-watch-text')}>
                {s.state === 'sent' ? t.photoSent : notSent(s) ? t.photoFailed : s.state === 'waiting' ? t.photoWaiting : '…'}
              </figcaption>
              {(notSent(s) || s.state === 'waiting') && (
                <button onClick={() => send(s)} className="absolute inset-0 grid place-items-center rounded-[12px] pb-9">
                  <span className="rounded-full bg-ink px-2 py-1 text-[11px] font-extrabold text-[var(--fm-solid)]">{t.photoRetry}</span>
                </button>
              )}
            </figure>
          ))}
          {shots.length < 10 && (
            <button onClick={() => file.current?.click()} aria-label={t.addPhoto}
              className="flex size-24 items-center justify-center rounded-[12px] border-2 border-dashed border-[var(--fm-park-dot)] text-muted-ink">
              <Camera className="size-7" />
            </button>
          )}
          <input ref={file} type="file" accept="image/*" capture="environment" multiple hidden
            onChange={e => { const fs = Array.from(e.target.files ?? []); e.target.value = ''; addPhotos(fs) }} />
        </div>
        <label className="flex flex-col gap-1.5 text-[15px] font-extrabold">{t.receiver}
          <input value={receiver} onChange={e => setReceiver(e.target.value)} maxLength={80} placeholder={t.receiverPh} autoComplete="name"
            className="min-h-12 rounded-[12px] border border-line px-3.5 text-[16px] font-normal outline-none focus-visible:border-amber" />
        </label>
        <div className="flex flex-col gap-1.5">
          <span className="text-[15px] font-extrabold">{t.signature}</span>
          <div className="relative">
            <canvas ref={canvas} aria-label={t.signHere} role="img" onPointerDown={down} onPointerMove={move}
              onPointerUp={() => { drawing.current = false }} onPointerCancel={() => { drawing.current = false }}
              className="h-[130px] w-full touch-none rounded-[12px] border border-line" />
            {!signed && <span className="pointer-events-none absolute inset-0 grid place-items-center text-[14px] text-muted-ink">{t.signHere}</span>}
            <button onClick={clear} className="absolute top-2 right-2 min-h-8 rounded-[8px] px-2 text-[13px] font-bold text-muted-ink">{t.clear}</button>
          </div>
        </div>
        <label className="flex min-h-11 items-center gap-2.5 text-[14px] text-[var(--fm-park-text)]">
          <input type="checkbox" checked={damaged} onChange={e => setDamaged(e.target.checked)} className="size-[22px] accent-[var(--fm-act)]" />
          {t.damaged}
        </label>
        {damaged && (
          <textarea value={note} onChange={e => setNote(e.target.value)} rows={2} maxLength={300} placeholder={t.damagedPh} aria-label={t.damaged}
            className="rounded-[12px] border border-line p-2.5 text-[16px] outline-none focus-visible:border-amber" />
        )}
      </section>
      <div className="flex-1" />
      <div className="px-4 pt-3 pb-7">
        <button disabled={busy || !ready || !d.allowed.delivered}
          onClick={() => onDelivered({ receiver: receiver.trim(), signed, photos: shots.filter(s => !notSent(s)).length, damaged, note: note.trim() })}
          className="min-h-14 w-full rounded-[16px] bg-amber text-[17px] font-extrabold text-on-amber disabled:opacity-50">{t.delivered}</button>
        <p className="mt-2 text-center text-[13px] text-muted-ink">{ready ? t.worksOffline : t.needSign}</p>
      </div>
      <Toaster position="top-center" />
    </main>
  )
}
