import { useCallback, useEffect, useLayoutEffect, useRef, useState, type CSSProperties } from 'react'
import { AnimatePresence } from 'motion/react'
import { toast } from 'sonner'
import { t, tr, useLang, type Lang } from '@/i18n'
import { Toaster } from '@/components/ui/sonner'
import { TooltipProvider } from '@/components/ui/tooltip'
import { api, ApiError, logout, logoutAll, me, onLoginRequired, setLanguage } from '@/lib/api'
import { EmptyFleet, LoadError, OfflineBanner, ServiceAlerts, serviceAlerts, type QueuedChange } from '@/components/States'
import { can, hhmm, type AttentionItem } from '@/lib/fleet'
import type { AiAction, Approval, User } from '@/lib/types'
import { useFleet } from '@/hooks/useFleet'
import { useTheme } from '@/hooks/useTheme'
import { useLite } from '@/hooks/useLite'
import { Login } from '@/components/Login'
import { TopBar, type Page } from '@/components/TopBar'
import { FleetMap, type MapFocus } from '@/components/map/FleetMap'
import { NeedsYou } from '@/components/NeedsYou'
import { AiTeam } from '@/components/AiTeam'
import { VehicleSheet } from '@/components/VehicleSheet'
import { WhatIfDialog, type WhatIfStart } from '@/components/WhatIf'
import { Tour } from '@/components/Tour'
import { ApprovalDialog, ChangePasswordDialog, LogoutAllDialog, MessageDialog } from '@/components/Dialogs'
import { ForcedPasswordChange } from '@/components/ChangePassword'
import { Chat } from '@/components/Chat'
import { VehicleSymbols } from '@/components/VehicleSymbols'
import { Btn } from '@/components/fm'
import { Plus } from 'lucide-react'
import { OrdersPage } from '@/pages/Orders'
import { cn } from '@/lib/utils'
import { GtmPage } from '@/pages/Gtm'
import { ReportsPage } from '@/pages/Reports'
import { FleetPage } from '@/pages/Fleet'
import { FuelServicePage } from '@/pages/FuelService'
import { ActivityPage } from '@/pages/Activity'
import { ShiftPage } from '@/pages/Shift'
import { OverviewPage } from '@/pages/Overview'
import { CompaniesPage } from '@/pages/Companies'
import { SettingsPage } from '@/pages/Settings'
import { SetupPage } from '@/pages/Setup'
import { SetupBanner, SetupWaiting } from '@/components/SetupNotice'

const PAGES: Page[] = ['overview', 'companies','shift', 'map', 'fleet', 'orders', 'fuel', 'activity', 'reports', 'settings', 'gtm', 'setup']
/** null = your home screen: My shift for dispatchers, the map for everyone else. */
const pageFromHash = (): Page | null => {
  const p = location.hash.replace(/^#\/?/, '') as Page
  return PAGES.includes(p) ? p : null
}

function errText(e: unknown) { return e instanceof Error ? e.message : String(e) }

/** "Decision A3", "Assign J12", ... for the offline queue. */
function changeLabel(path: string) {
  const p = decodeURIComponent(path), c = t.shell.change
  const id = (re: RegExp) => re.exec(p)?.[1] ?? ''
  if (p.startsWith('/api/approvals/')) return c.decision(id(/approvals\/([^/]+)/))
  if (p.endsWith('/assign')) return c.assign(id(/orders\/([^/]+)/))
  if (p.endsWith('/undo')) return c.undo(id(/actions\/([^/]+)/))
  if (p.endsWith('/redo')) return c.redo(id(/actions\/([^/]+)/))
  if (p.endsWith('/message')) return c.message(id(/vehicles\/([^/]+)/))
  if (p.endsWith('/energy_stop')) return c.fuelStop(id(/vehicles\/([^/]+)/))
  if (p.endsWith('/back-in-use')) return c.backInUse(id(/vehicles\/([^/]+)/))
  if (p === '/api/orders') return c.newOrder
  if (p === '/api/event') return c.event
  return c.other
}

export default function App() {
  useLang()                     // everything on the page changes with the language
  const [user, setUser] = useState<User | null>(null)
  const [booting, setBooting] = useState(true)
  const { theme, toggle } = useTheme()
  const feed = useFleet(!!user && user.role !== 'driver' && !user.must_change_password)
  const s = feed.state
  const [pageChoice, setPageState] = useState<Page | null>(pageFromHash)
  const unfinished = !!s?.setup && !s.setup.finished          // a new company: its admin starts with the setup
  const admin = user?.role === 'logistics_admin'
  const home: Page = user?.role === 'employee' ? 'shift' : user?.role === 'superadmin' ? 'overview' : admin && unfinished ? 'setup' : 'map'
  const notMine = (pageChoice === 'shift' && user?.role !== 'employee') || ((pageChoice === 'overview' || pageChoice === 'companies') && user?.role !== 'superadmin')
    || (pageChoice === 'settings' && !admin) || (pageChoice === 'setup' && (!admin || (!!s && !s.setup)))
  const page: Page = !pageChoice || notMine ? home : pageChoice
  // everybody else hears that it is still being set up, instead of an empty map or table
  const waiting = unfinished && !s?.setup?.ready && !admin && !['overview', 'companies', 'gtm'].includes(page)
  const [selected, setSelected] = useState<string | null>(null)
  const [fuelFor, setFuelFor] = useState('')          // Fuel and service: one vehicle, or '' for all
  const [focus, setFocus] = useState<MapFocus | null>(null)
  const [approvalId, setApprovalId] = useState<string | null>(null)
  const [msgFor, setMsgFor] = useState<string | null>(null)
  const [whatIf, setWhatIf] = useState<WhatIfStart | null>(null)
  const [whatIfCard, setWhatIfCard] = useState<AttentionItem | null>(null)   // a what-if with late deliveries
  const [tourOn, setTourOn] = useState(false)
  const [pasteText, setPasteText] = useState<string | null>(null)
  const tourAsked = useRef(new URLSearchParams(location.search).get('tour') === '1')
  const [chat, setChat] = useState<{ open: boolean; q: { text: string; key: number } | null }>({ open: false, q: null })
  const [newOrder, setNewOrder] = useState(false)
  const [askLogoutAll, setAskLogoutAll] = useState(false)
  const [askPassword, setAskPassword] = useState(false)
  const liteMode = useLite()
  const lite = liteMode.lite
  const top = useRef<HTMLElement>(null)
  const root = useRef<HTMLDivElement>(null)
  const [topH, setTopH] = useState(76)

  // ---- sign-in ----
  useEffect(() => {
    me().then(u => { setUser(u); setBooting(false) })
    return onLoginRequired(() => { setUser(null); setAskLogoutAll(false); setAskPassword(false) })
  }, [])
  useEffect(() => {
    if (user?.role === 'driver') location.replace('driver.html' + location.search)   // drivers get the phone page
  }, [user])

  // ---- simple hash routing: #/fleet, #/orders, ... ----
  const setPage = useCallback((p: Page) => {
    setPageState(p)
    history.replaceState(null, '', `${location.pathname}${location.search}#/${p}`)
  }, [])
  useEffect(() => {
    const on = () => setPageState(pageFromHash())
    window.addEventListener('hashchange', on)
    return () => window.removeEventListener('hashchange', on)
  }, [])

  useLayoutEffect(() => {
    if (!top.current) return
    const ro = new ResizeObserver(() => setTopH(top.current?.offsetHeight ?? 76))
    ro.observe(top.current)
    return () => ro.disconnect()
  }, [user])

  // on a phone the map page scrolls: another page, or a truck that was just chosen, starts at the top
  useEffect(() => { if (root.current) root.current.scrollTop = 0 }, [page, selected])

  const role = user?.role
  const canWrite = can.write(role)
  const vehicle = s && selected ? s.vehicles.find(v => v.id === selected) ?? null : null
  const approval = s && approvalId ? s.approvals.find(a => a.id === approvalId) ?? null : null
  const approvalFor = (id: string) => s?.approvals.find(a => `${a.title} ${a.summary}`.includes(id)) ?? null

  const selectVehicle = useCallback((id: string | null) => {
    setSelected(id)
    if (!id) return
    setPage('map')
    const v = feed.state?.vehicles.find(x => x.id === id)
    if (v && v.lon != null && v.lat != null) setFocus({ lon: v.lon, lat: v.lat, zoom: 10, key: Date.now() })
  }, [feed.state, setPage])

  // Demo tour (account menu, or ?tour=1 after signing in). The company admin also gets the sample orders.
  const startTour = useCallback(async () => {
    if (role === 'logistics_admin') {
      try { await api('/api/demo/sample', {}) } catch { /* the tour works without them */ }
    }
    setWhatIf(null)
    setPasteText(null)
    setTourOn(true)
  }, [role])
  // End the tour: close it and take the sample orders out again (company admin; others never added any).
  const endTour = useCallback(async () => {
    setTourOn(false)
    setPasteText(null)
    setWhatIf(null)
    if (role === 'logistics_admin') {
      try {
        const r = await api<{ removed: string[] }>('/api/demo/sample/remove', {})
        if (r.removed.length) toast.success(t.shell.tourEnded(r.removed.join(', ')))
      } catch { toast.error(t.shell.tourNotCleaned) }
    }
  }, [role])
  useEffect(() => {
    if (tourAsked.current && user && feed.state) { tourAsked.current = false; startTour() }
  }, [user, feed.state, startTour])

  // Offline: changes wait in a queue and send by themselves when the connection is back.
  const [queued, setQueued] = useState<QueuedChange[]>([])
  const enqueue = useCallback((path: string, body: unknown) => {
    setQueued(q => [...q, { path, body, label: changeLabel(path) }])
    toast(t.shell.savedOffline)
  }, [])
  const flushing = useRef(false)
  useEffect(() => {
    if (feed.offline || !queued.length || flushing.current) return
    flushing.current = true
    ;(async () => {
      const todo = queued
      setQueued([])
      let sent = 0
      for (const c of todo) {
        try { await api(c.path, c.body); sent++ } catch (e) {
          if (e instanceof ApiError) toast.error(`${c.label}: ${e.message}`)
          else { setQueued(q => [...q, c]); continue }     // still no connection: keep it
        }
      }
      if (sent) toast.success(t.shell.backOnline(sent))
      feed.refresh()
      flushing.current = false
    })()
  }, [feed.offline, queued, feed.refresh])
  const [dismissed, setDismissed] = useState<Set<string>>(new Set())

  async function write<T>(path: string, body: unknown, ok?: string): Promise<T | null> {
    if (feed.offline) { enqueue(path, body); return null }
    try {
      const r = await api<T>(path, body)
      if (ok) toast.success(ok)
      feed.refresh()
      return r
    } catch (e) {
      if (!(e instanceof ApiError)) { enqueue(path, body); return null }    // network error, not a refusal
      toast.error(errText(e))
      return null
    }
  }

  async function onAttention(it: AttentionItem) {
    const a = it.action
    if (!a) return
    if (a.kind === 'approval') setApprovalId(a.id)
    else if (a.kind === 'vehicle') selectVehicle(a.id)
    else if (a.kind === 'service') { setFuelFor(a.id); setPage('fuel') }
    else if (a.kind === 'energy') await write(`/api/vehicles/${encodeURIComponent(a.id)}/energy_stop`, {}, t.shell.stopAdded(a.id))
    else if (a.kind === 'assign') await write(`/api/orders/${encodeURIComponent(a.id)}/assign`, { vehicle_id: a.vehicle ?? null },
      t.shell.assignedTo(a.id, a.vehicle ?? t.shell.bestVehicle))
    else if (a.kind === 'dismiss') setWhatIfCard(null)
    else if (a.kind === 'job') {
      const j = s?.jobs.find(x => x.id === a.id)
      if (j) setFocus({ lon: j.pickup.lon, lat: j.pickup.lat, zoom: 11, key: Date.now() })
    }
  }

  async function decide(a: Approval, optionId: string, approve: boolean) {
    const r = await write<{ ok: boolean; decided_by?: string; error?: string }>(`/api/approvals/${a.id}`, { option_id: optionId, approve })
    if (r?.ok) { toast.success(approve ? t.shell.approved : t.shell.rejected); setApprovalId(null) }
    else if (r && !r.ok) toast.error(r.error ? tr(r.error) : t.shell.notApplied)
  }

  async function undoAction(a: AiAction, reason: string, askFirst: boolean) {
    const r = await write<{ ok: boolean; instead?: string; error?: string }>(`/api/actions/${encodeURIComponent(a.id)}/undo`,
      { reason, ask_first: askFirst })
    if (r?.ok) toast.success([t.shell.undone, tr(r.instead ?? ''), askFirst ? t.shell.askFirstOn : t.shell.remembers].filter(Boolean).join(' '))
    else if (r && !r.ok) toast.error(r.error ? tr(r.error) : t.shell.notUndone)
    return !!r?.ok
  }

  async function redoAction(a: AiAction) {
    const r = await write<{ ok: boolean; done?: string; error?: string }>(`/api/actions/${encodeURIComponent(a.id)}/redo`, {})
    if (r?.ok) toast.success(`${t.shell.redone} ${tr(r.done ?? '')}`)
    else if (r && !r.ok) toast.error(r.error ? tr(r.error) : t.shell.notRedone)
    return !!r?.ok
  }

  if (booting) return null
  if (!user) return <><VehicleSymbols /><Login onSignedIn={setUser} /></>
  if (user.role === 'driver') return null
  const signOut = async () => { await logout(); setUser(null) }
  const chooseLang = async (l: Lang) => {
    const r = await setLanguage(l, user)
    if (r !== 'ok') toast.error(r === 'not saved' ? t.shell.languageNotSaved : t.shell.languageNotLoaded)
  }
  if (user.must_change_password) return <ForcedPasswordChange user={user} onDone={setUser} onSignOut={signOut} />

  const alerts = s ? serviceAlerts(s).filter(a => !dismissed.has(a.key)) : []
  const showBanner = admin && unfinished && page !== 'setup' && !(page === 'map' && !s?.vehicles.length)
  const sheetPad = vehicle ? (lite ? 120 : 260) : 40
  const gap = lite ? 12 : 20
  const panelTop = lite ? topH + 12 : topH + 20 + 16
  const panelStyle = { top: panelTop, maxHeight: `calc(100% - ${panelTop + gap}px)` }

  return (
    <TooltipProvider>
      <VehicleSymbols />
      <div ref={root} className={cn('relative h-full overflow-hidden bg-background text-ink',
        page === 'map' && !waiting && 'max-[900px]:overflow-x-hidden max-[900px]:overflow-y-auto')}>
        <header ref={top} className={cn('pointer-events-none absolute z-20',
          lite ? 'top-0 right-0 left-0' : 'top-5 right-5 left-5 max-[900px]:fixed max-[900px]:top-2 max-[900px]:right-2 max-[900px]:left-2')}>
          <TopBar state={s} user={user} page={page} onPage={setPage} onSelectVehicle={selectVehicle}
            extra={page === 'orders' && canWrite && !waiting
              ? <Btn tone="primary" className="h-[42px] min-h-0 rounded-[12px] max-sm:px-3" onClick={() => setNewOrder(true)}><Plus className="size-4" /><span className="max-sm:sr-only">{t.shell.newOrder}</span></Btn>
              : undefined}
            lite={lite} liteAuto={liteMode.auto} liteReason={liteMode.reason} onLite={liteMode.toggle} onLiteReset={liteMode.reset}
            onTour={startTour}
            onAsk={q => setChat({ open: true, q: { text: q, key: Date.now() } })}
            onEvent={type => write('/api/event', { type, vehicle_id: selected }, t.shell.eventStarted)}
            onWhatIf={() => setWhatIf(selected ? { kind: 'breakdown', vehicle: selected } : { kind: 'breakdown' })}
            onControl={(action, value) => write('/api/control', { action, value })}
            theme={theme} onTheme={toggle} onLang={chooseLang} onLogout={signOut} onChangePassword={user.role === 'guest' ? undefined : () => setAskPassword(true)}
            onLogoutAll={user.role === 'guest' ? undefined : () => setAskLogoutAll(true)} />
          {(feed.offline || alerts.length > 0 || showBanner) && (
            <div className={cn('mx-auto mt-2 flex w-[min(640px,calc(100%-24px))] flex-col gap-2', lite && 'mt-3')}>
              {feed.offline && <OfflineBanner since={s ? hhmm(s.clock) : null} queued={queued} onRetry={feed.refresh} />}
              {!feed.offline && <ServiceAlerts alerts={alerts} onDismiss={k => setDismissed(d => new Set(d).add(k))} />}
              {showBanner && <SetupBanner />}
            </div>
          )}
        </header>

        {/* stays on every page, so it doesn't load again; behind another page nothing in it can get the focus */}
        <div inert={page !== 'map' || waiting} role={page === 'map' && !waiting ? 'main' : undefined}
          style={{ '--map-top': `${lite ? topH : topH + 16}px` } as CSSProperties}
          className="absolute inset-0 max-[900px]:relative max-[900px]:mt-[var(--map-top)] max-[900px]:h-[360px]">
          <h1 className="sr-only">{t.shell.nav.map}</h1>
          <FleetMap state={s} theme={theme} lite={lite} selected={selected} onSelect={selectVehicle} focus={focus} bottomPad={sheetPad}
            onSlow={liteMode.reportSlow} offline={feed.offline} />
        </div>

        {s && waiting && (
          <main className="absolute inset-0 z-10 grid grid-cols-[minmax(0,1fr)] place-items-center bg-background px-3 pb-5" style={{ paddingTop: panelTop }}>
            <SetupWaiting state={s} admin={false} />
          </main>
        )}

        {s && page === 'map' && !waiting && (
          <>
            <NeedsYou state={s} canWrite={canWrite} compact={lite} onAction={onAttention} extra={whatIfCard ? [whatIfCard] : undefined}
              className={cn('absolute z-10 max-[900px]:static max-[900px]:m-3 max-[900px]:w-auto', lite ? 'left-3 w-[300px]' : 'left-5 w-[360px]')}
              style={panelStyle} />
            <AiTeam state={s} log={feed.log} showGtm={can.gtm(role)} rail={lite} style={panelStyle}
              className={lite ? 'absolute right-3 z-10 max-[900px]:hidden' : 'absolute right-5 z-10 w-[320px] max-[900px]:static max-[900px]:m-3 max-[900px]:w-auto'} />
            <AnimatePresence>
              {vehicle && (
                <VehicleSheet key={vehicle.id} v={vehicle} approval={approvalFor(vehicle.id)} canWrite={canWrite} compact={lite}
                  onClose={() => setSelected(null)} onMessage={() => setMsgFor(vehicle.id)}
                  onEnergy={async () => { await write(`/api/vehicles/${encodeURIComponent(vehicle.id)}/energy_stop`, {}, t.shell.stopAdded(vehicle.id)) }}
                  onBackInUse={async () => { await write(`/api/vehicles/${encodeURIComponent(vehicle.id)}/back-in-use`, {}, t.shell.backInUse(vehicle.id)) }}
                  onService={() => { setFuelFor(vehicle.id); setPage('fuel') }}
                  onReview={a => setApprovalId(a.id)}
                  onWhatIf={() => setWhatIf({ kind: 'breakdown', vehicle: vehicle.id })}
                  className={cn('absolute z-20 max-[900px]:fixed max-[900px]:inset-x-2 max-[900px]:bottom-2 max-[900px]:max-h-[55dvh] max-[900px]:w-auto max-[900px]:translate-x-0 max-[900px]:overflow-y-auto',
                    lite ? 'bottom-3 left-1/2 w-[min(560px,calc(100%-400px))] -translate-x-1/2' : 'right-[360px] bottom-5 left-[400px]')} />
              )}
            </AnimatePresence>
          </>
        )}

        {s && page !== 'map' && !waiting && (
          <main className="absolute inset-0 z-10 flex flex-col bg-background px-5 pb-5" style={{ paddingTop: panelTop }}>
            {page === 'gtm' && can.gtm(role) && <GtmPage />}
            {page === 'reports' && can.history(role) && <ReportsPage state={s} onSettings={() => setPage('settings')} />}
            {page === 'overview' && role === 'superadmin' && <OverviewPage state={s} />}
            {page === 'companies' && role === 'superadmin' && <CompaniesPage />}
            {page === 'settings' && can.admin(role) && <SettingsPage state={s} me={user.username} />}
            {page === 'setup' && admin && <SetupPage state={s} me={user.username} onChanged={feed.refresh} onLeave={() => setPage('map')} />}
            {page === 'shift' && (
              <ShiftPage state={s} log={feed.log} onSelectVehicle={selectVehicle} onReview={a => setApprovalId(a.id)}
                onAttention={onAttention} onMessage={setMsgFor} />
            )}
            {page === 'fleet' && <FleetPage state={s} log={feed.log} onSelect={selectVehicle} lastOk={feed.lastOk} />}
            {page === 'fuel' && <FuelServicePage state={s} vehicle={fuelFor} onVehicle={setFuelFor} onChanged={feed.refresh} onSelectVehicle={selectVehicle} />}
            {page === 'activity' && <ActivityPage state={s} log={feed.log} onSelectVehicle={selectVehicle} onUndo={undoAction} onRedo={redoAction} />}
            {page === 'orders' && (
              <OrdersPage state={s} canWrite={canWrite} newOrder={newOrder} onNewOrderClose={() => setNewOrder(false)}
                onWhatIf={o => setWhatIf({ kind: 'order', ...o })} pasteText={pasteText} onPasteOpened={() => setPasteText(null)}
                onAssign={async (jid, vid) => !!(await write<{ ok: boolean }>(`/api/orders/${encodeURIComponent(jid)}/assign`, { vehicle_id: vid ?? null },
                  vid ? t.shell.assignedTo(jid, vid) : t.shell.assigned(jid)))}
                onCreate={async o => {
                  const r = await write<{ ok: boolean; job: { id: string } }>('/api/orders', o)
                  if (r?.ok) toast.success(t.shell.orderCreated(r.job.id))
                  return !!r?.ok
                }}
                onReview={a => setApprovalId(a.id)} onShowVehicle={selectVehicle} />
            )}
          </main>
        )}

        {s && page === 'map' && !waiting && s.vehicles.length === 0 && (
          <div className="pointer-events-none absolute inset-0 z-10 grid grid-cols-[minmax(0,1fr)] place-items-center">
            {admin && unfinished ? <SetupWaiting state={s} admin className="pointer-events-auto" /> : <EmptyFleet className="pointer-events-auto" />}
          </div>
        )}

        {!s && (
          <div className="absolute inset-0 z-10 grid place-items-center">
            <LoadError error={feed.error} onRetry={feed.refresh} />
          </div>
        )}
      </div>

      <ApprovalDialog approval={approval} onClose={() => setApprovalId(null)} onDecide={decide} />
      {whatIf && s && <WhatIfDialog start={whatIf} state={s} onClose={() => setWhatIf(null)} onProblem={setWhatIfCard} />}
      {tourOn && s && <Tour onEnd={endTour}
        ctx={{ state: s, canWrite, setPage, selectVehicle,
          openWhatIf: st => setWhatIf(st),
          // clear first, so going Back to this step opens the dialog again
          openPaste: text => { setPasteText(null); window.setTimeout(() => setPasteText(text), 0) } }} />}
      <MessageDialog vehicle={msgFor} driver={s?.vehicles.find(v => v.id === msgFor)?.driver ?? t.shell.theDriver}
        onClose={() => setMsgFor(null)}
        onSend={async text => { const r = await write(`/api/vehicles/${encodeURIComponent(msgFor!)}/message`, { text }, t.shell.messageSent); if (r) setMsgFor(null) }} />
      {askPassword && <ChangePasswordDialog user={user} onClose={() => setAskPassword(false)}
        onDone={u => { setUser(u); setAskPassword(false); toast.success(t.password.done) }} />}
      {askLogoutAll && <LogoutAllDialog onClose={() => setAskLogoutAll(false)}
        onConfirm={async () => {
          try { await logoutAll(); setAskLogoutAll(false); setUser(null) }
          catch (e) { toast.error(e instanceof ApiError ? e.message : t.shell.stillLoggedIn) }
        }} />}
      {canWrite && <Chat open={chat.open} question={chat.q} onClose={() => setChat(c => ({ ...c, open: false }))} />}
      <Toaster position="bottom-center" />
    </TooltipProvider>
  )
}
