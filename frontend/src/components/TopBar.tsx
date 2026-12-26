import { useEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import { FlaskConical, KeyRound, LogOut, MonitorX, Moon, Search, Sparkles, Sun, Pause, Play, Gauge, Presentation } from 'lucide-react'
import { LANG_NAME, LANGS, t, tr, useLang, type Lang } from '@/i18n'
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuLabel, DropdownMenuSeparator, DropdownMenuTrigger } from '@/components/ui/dropdown-menu'
import { cn } from '@/lib/utils'
import { Switch } from '@/components/ui/switch'
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'
import { can, eur, sourceLabel, STATUS, statusOf, type StatusKey } from '@/lib/fleet'
import type { FleetState, User } from '@/lib/types'
import type { LiteReason } from '@/hooks/useLite'
import { Logo, Panel } from './fm'
import { VehicleGlyph } from './VehicleSymbols'

export type Page = 'overview' | 'companies' | 'shift' | 'map' | 'fleet' | 'orders' | 'fuel' | 'activity' | 'reports' | 'settings' | 'gtm' | 'setup'

const NAV: { id: Exclude<Page, 'setup'>; show?: (u: User) => boolean }[] = [
  { id: 'overview', show: u => u.role === 'superadmin' },
  { id: 'companies', show: u => u.role === 'superadmin' },
  { id: 'shift', show: u => u.role === 'employee' },
  { id: 'map' }, { id: 'fleet' }, { id: 'orders' }, { id: 'fuel' },

  { id: 'activity' }, { id: 'reports', show: u => can.history(u.role) },
  { id: 'settings', show: u => can.admin(u.role) },
  { id: 'gtm', show: u => can.gtm(u.role) },
]

const EVENTS = ['traffic', 'weather', 'breakdown', 'urgent_order'] as const       // the texts are in t.shell.events

function StatusPills({ state }: { state: FleetState }) {
  const n = { route: 0, risk: 0, act: 0 }
  for (const v of state.vehicles) {
    const s = statusOf(v)
    if (s === 'route' || s === 'risk' || s === 'act') n[s]++
  }
  const pills: [StatusKey, string][] = [['route', t.shell.onRoute(n.route)], ['risk', t.shell.delayRisk(n.risk)], ['act', t.shell.actNow(n.act)]]
  return (
    <div className="hidden gap-1.5 lg:flex" aria-label={t.shell.fleetStatus}>
      {pills.map(([k, label]) => (
        <span key={k} className="rounded-full px-2.5 py-1.5 text-[13px] font-bold whitespace-nowrap"
          style={{ background: STATUS[k].tint, color: STATUS[k].text }}>{label}</span>
      ))}
    </div>
  )
}

export function TopBar({ state, user, page, onPage, onSelectVehicle, onAsk, onEvent, onWhatIf, onControl, theme, onTheme, onLang, onLogout, onLogoutAll, onChangePassword, extra,
  lite, liteAuto, liteReason, onLite, onLiteReset, onTour }: {
  onTour?: () => void
  state: FleetState | null
  user: User
  page: Page
  onPage: (p: Page) => void
  onSelectVehicle: (id: string) => void
  onAsk: (q: string) => void
  onEvent: (type: string) => void
  onWhatIf?: () => void
  onControl: (action: string, value?: number) => void
  theme: 'light' | 'dark'
  onTheme: () => void
  onLang: (l: Lang) => void
  onLogout: () => void
  onLogoutAll?: () => void
  onChangePassword?: () => void
  extra?: ReactNode
  lite: boolean
  liteAuto: boolean
  liteReason: LiteReason | null
  onLite: () => void
  onLiteReset: () => void
}) {
  const lang = useLang()
  const nav = useRef<HTMLElement>(null)
  // on a phone the row of screens is wider than the page: keep the current one in view
  useEffect(() => {
    const el = nav.current, on = el?.querySelector<HTMLElement>('[aria-current]')
    if (el && on) el.scrollLeft = on.offsetLeft - (el.clientWidth - on.offsetWidth) / 2
  }, [page, lang])
  const [q, setQ] = useState('')
  const [open, setOpen] = useState(false)
  const [hi, setHi] = useState(0)
  const input = useRef<HTMLInputElement>(null)

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') { e.preventDefault(); input.current?.focus(); setOpen(true) }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [])

  const matches = useMemo(() => {
    const x = q.trim().toLowerCase()
    if (!x || !state) return []
    return state.vehicles.filter(v => v.id.toLowerCase().includes(x) || v.id.toLowerCase().replace('lv-', '') === x
      || v.driver.toLowerCase().includes(x) || (v.job_id ?? '').toLowerCase() === x).slice(0, 6)
  }, [q, state])
  const options = [...matches.map(v => ({ kind: 'v' as const, id: v.id })), ...(q.trim() && can.write(user.role) ? [{ kind: 'ask' as const, id: q.trim() }] : [])]

  function choose(i: number) {
    const o = options[i]
    if (!o) return
    if (o.kind === 'v') onSelectVehicle(o.id)
    else onAsk(o.id)
    setQ('')
    setOpen(false)
    input.current?.blur()
  }

  const k = state?.kpi
  const c = state?.status_counts ?? {}
  const onRoad = (c.to_pickup || 0) + (c.to_dropoff || 0) + (c.to_depot || 0) + (c.to_fuel || 0)
  const stats: [string, string][] = state && k ? [
    [`${onRoad}`, t.shell.onTheRoad(state.vehicles.length)],
    [`${k.on_time_pct}%`, t.shell.onTime],
    ...(k.costs_known === false ? [[t.map.notKnown, t.shell.fuelNotKnown] as [string, string]]
      : k.fuel_cost != null ? [[eur(k.fuel_cost + (k.energy_cost ?? 0)), t.shell.fuelToday] as [string, string]] : []),
    [`${k.delivered}`, t.shell.delivered],
  ] : []
  const live = state?.company.mode === 'live'        // its own trucks on the real clock: nothing to simulate or speed up
  const initials = user.name.split(/\s+/).map(w => w[0]).join('').slice(0, 2).toUpperCase()

  return (
    // super admin: dark platform bar (dark tokens scoped to the bar) with the amber "Super admin" chip
    <Panel className={cn('pointer-events-auto flex flex-wrap items-center gap-2 lg:gap-3',
      lite ? 'min-h-14 rounded-none border-x-0 border-t-0 px-4 py-1.5' : 'py-2.5 pr-3 pl-4', user.role === 'superadmin' && 'dark')}
      style={user.role === 'superadmin' ? { background: '#18191C', borderColor: 'rgba(255,255,255,0.08)' } : undefined}>
      <div className="flex max-w-full flex-wrap items-center gap-x-2.5 gap-y-1">
        <Logo />
        <span className="text-[18px] font-extrabold tracking-[-0.3px]">FleetMind</span>
        {user.role === 'superadmin' && <span className="rounded-full bg-amber px-2.5 py-0.5 text-[12px] font-extrabold text-on-amber">{t.common.role.superadmin}</span>}
        {user.role === 'employee' && <span className="hidden rounded-full bg-load-tint px-2.5 py-0.5 text-[12px] font-extrabold text-load-text 2xl:inline">{t.common.role.employee}</span>}
        {user.role === 'guest' && <span className="rounded-full bg-chip px-2.5 py-0.5 text-[12px] font-bold text-muted-ink">{t.shell.guestChip}</span>}
        {state && (
          <span title={live ? t.shell.liveTitle : t.shell.simulationTitle}
            className={cn('rounded-full border px-2.5 py-0.5 text-[12px] font-extrabold whitespace-nowrap',
              live ? 'border-transparent bg-good-tint text-good-text' : 'border-dashed border-line text-muted-ink')}>{sourceLabel(state)}</span>
        )}
      </div>

      <nav ref={nav} aria-label={t.shell.screens} className="scroll-thin relative flex max-w-full gap-0.5 overflow-x-auto rounded-[14px] bg-chip p-1">
        {NAV.filter(n => !n.show || n.show(user)).map(n => (
          <button key={n.id} onClick={() => onPage(n.id)} aria-current={page === n.id ? 'page' : undefined}
            className={cn('min-h-9 shrink-0 rounded-[10px] px-3 text-[13px] font-bold whitespace-nowrap transition-colors',
              page === n.id ? 'bg-solid text-ink shadow-[0_1px_2px_rgba(24,25,28,.08)]' : 'text-muted-ink hover:text-ink')}>
            {t.shell.nav[n.id]}
          </button>
        ))}
      </nav>

      <div className="relative min-w-[130px] flex-[1_1_130px] sm:min-w-[200px] sm:flex-[1_1_220px] max-w-[420px]">
        <label htmlFor="cmd" className="sr-only">{can.write(user.role) ? t.shell.search : t.shell.searchOnly}</label>
        <div className="fm-field flex items-center gap-2.5 rounded-[14px] bg-chip px-3.5 py-2.5">
          <Search className="size-4 text-muted-ink" aria-hidden="true" />
          <input id="cmd" ref={input} value={q} autoComplete="off" role="combobox" aria-expanded={open && options.length > 0}
            aria-controls="cmd-list" placeholder={can.write(user.role) ? t.shell.search : t.shell.searchOnly}
            onChange={e => { setQ(e.target.value); setOpen(true); setHi(0) }}
            onFocus={() => setOpen(true)} onBlur={() => setTimeout(() => setOpen(false), 150)}
            onKeyDown={e => {
              if (e.key === 'ArrowDown') { e.preventDefault(); setHi(h => Math.min(h + 1, options.length - 1)) }
              else if (e.key === 'ArrowUp') { e.preventDefault(); setHi(h => Math.max(h - 1, 0)) }
              else if (e.key === 'Enter') { e.preventDefault(); choose(hi) }
              else if (e.key === 'Escape') { setQ(''); input.current?.blur() }
            }}
            className="min-w-0 flex-1 bg-transparent text-[14px] text-ink outline-none placeholder:text-muted-ink" />
          <kbd className="hidden rounded-md sm:inline border border-line px-1.5 py-0.5 text-[12px] font-bold text-muted-ink">Ctrl K</kbd>
        </div>
        {open && options.length > 0 && (
          <ul id="cmd-list" role="listbox" className="glass absolute top-[calc(100%+6px)] right-0 left-0 z-30 rounded-[16px] p-1.5">
            {options.map((o, i) => {
              const v = o.kind === 'v' ? state?.vehicles.find(x => x.id === o.id) : null
              return (
                <li key={o.kind + o.id} role="option" aria-selected={i === hi}
                  onMouseDown={e => { e.preventDefault(); choose(i) }} onMouseEnter={() => setHi(i)}
                  className={cn('flex cursor-pointer items-center gap-3 rounded-[12px] px-2.5 py-2', i === hi && 'bg-chip')}>
                  {v ? <><VehicleGlyph v={v} size="sm" angle={0} /><span className="font-bold">{v.id}</span>
                    <span className="truncate text-[13px] text-muted-ink">{v.driver} · {v.label}</span></>
                    : <><Sparkles className="size-4 text-amber-text" /><span className="truncate">{t.shell.askTeam}: <b>{o.id}</b></span></>}
                </li>
              )
            })}
          </ul>
        )}
      </div>

      <div className="hidden flex-1 lg:block" />
      {lite ? state && <StatusPills state={state} /> : (
        <div className="hidden gap-1.5 xl:flex" aria-label={t.shell.keyNumbers}>
          {stats.map(([b, what]) => (
            <span key={what} className="rounded-[12px] bg-chip px-3 py-2 text-[13px] whitespace-nowrap">
              <b className="num text-[15px]">{b}</b><span className="text-muted-ink">{what}</span>
            </span>
          ))}
        </div>
      )}

      {extra}

      <Tooltip>
        <TooltipTrigger asChild>
          <label className="hidden min-h-10 cursor-pointer sm:flex items-center gap-2 rounded-[10px] border border-line px-3 text-[13px] font-bold select-none">
            <Switch checked={lite} onCheckedChange={onLite} aria-label={t.shell.lite} />
            <span>{t.shell.lite}</span>
          </label>
        </TooltipTrigger>
        <TooltipContent side="bottom" className="max-w-64">
          {liteAuto
            ? (liteReason ? t.shell.liteOn[liteReason] : t.shell.liteOff)
            : t.shell.liteYours}
        </TooltipContent>
      </Tooltip>

      {(live ? can.admin(user.role) : can.admin(user.role) || can.sim(user.role)) && (
        <DropdownMenu>
          <DropdownMenuTrigger aria-label={live ? t.shell.whatIfMenu : t.shell.simulateMenu}
            className="flex size-10 items-center justify-center rounded-[12px] bg-chip text-ink outline-none focus-visible:outline-2 focus-visible:outline-amber">
            <FlaskConical className="size-[18px]" />
          </DropdownMenuTrigger>
          <DropdownMenuContent align="end" className="w-64 rounded-[16px] p-1.5">
            {can.admin(user.role) && <>
              {onWhatIf && <>
                <DropdownMenuItem onSelect={onWhatIf} className="flex-col items-start gap-0 rounded-[10px] py-2">
                  <span className="font-bold">{t.shell.whatIf}</span><span className="text-[12px] text-muted-ink">{t.shell.whatIfHint}</span>
                </DropdownMenuItem>
                {!live && <DropdownMenuSeparator />}
              </>}
              {!live && <DropdownMenuLabel>{t.shell.simulate}</DropdownMenuLabel>}
              {!live && EVENTS.map(e => (
                <DropdownMenuItem key={e} onSelect={() => onEvent(e)} className="flex-col items-start gap-0 rounded-[10px] py-2">
                  <span className="font-bold">{t.shell.events[e][0]}</span><span className="text-[12px] text-muted-ink">{t.shell.events[e][1]}</span>
                </DropdownMenuItem>
              ))}
            </>}
            {!live && can.sim(user.role) && <>
              {can.admin(user.role) && <DropdownMenuSeparator />}
              <DropdownMenuLabel>{t.shell.demoClock} {state ? `· ${tr(state.clock)}` : ''}</DropdownMenuLabel>
              <DropdownMenuItem onSelect={() => onControl(state?.paused ? 'resume' : 'pause')} className="rounded-[10px]">
                {state?.paused ? <Play className="size-4" /> : <Pause className="size-4" />}{state?.paused ? t.shell.resume : t.shell.pause}
              </DropdownMenuItem>
              {[1, 2, 5].map(x => (
                <DropdownMenuItem key={x} onSelect={() => onControl('speed', x)} className="rounded-[10px]">
                  <Gauge className="size-4" />{t.shell.speed(x)}{state?.speed === x ? ' ✓' : ''}
                </DropdownMenuItem>
              ))}
            </>}
          </DropdownMenuContent>
        </DropdownMenu>
      )}

      <button onClick={onTheme} aria-label={theme === 'dark' ? t.shell.lightMode : t.shell.darkMode}
        className="flex size-10 items-center justify-center rounded-[12px] bg-chip text-ink focus-visible:outline-2 focus-visible:outline-amber">
        {theme === 'dark' ? <Sun className="size-[18px]" /> : <Moon className="size-[18px]" />}
      </button>

      <DropdownMenu>
        <DropdownMenuTrigger aria-label={t.shell.account(user.name)}
          className="flex size-10 items-center justify-center rounded-full bg-amber-tint text-[14px] font-extrabold text-amber-text outline-none focus-visible:outline-2 focus-visible:outline-amber">
          <span aria-hidden="true">{initials}</span>
        </DropdownMenuTrigger>
        <DropdownMenuContent align="end" className="w-72 max-w-[calc(100vw-16px)] rounded-[16px] p-1.5">
          <DropdownMenuLabel className="flex flex-col">
            <span className="text-[14px] font-bold text-ink">{user.name}</span>
            <span className="text-[12px] font-medium text-muted-ink">{t.common.role[user.role]}{state?.company ? ` · ${state.company.name}` : ''}</span>
            {state?.me.approval_limit_eur != null && <span className="text-[12px] font-medium text-muted-ink">{t.shell.approveUpTo(eur(state.me.approval_limit_eur))}</span>}
          </DropdownMenuLabel>
          <DropdownMenuSeparator />
          <div role="group" aria-label={t.common.language} className="flex gap-1 px-1 py-1">
            {LANGS.map(l => (
              <DropdownMenuItem key={l} role="menuitemradio" aria-checked={lang === l} aria-label={LANG_NAME[l]} lang={l}
                onSelect={e => { e.preventDefault(); if (l !== lang) onLang(l) }}
                className={cn('min-h-10 flex-1 justify-center rounded-[10px] text-[13px] font-extrabold uppercase', lang === l && 'bg-ink text-[var(--fm-solid)] focus:bg-ink focus:text-[var(--fm-solid)]')}>{l}</DropdownMenuItem>
            ))}
          </div>
          <DropdownMenuSeparator />
          <DropdownMenuItem role="menuitemcheckbox" aria-checked={lite} onSelect={onLite} className="rounded-[10px] sm:hidden">
            <Gauge className="size-4" />{t.shell.lite}{lite && ' ✓'}</DropdownMenuItem>
          {!liteAuto && <DropdownMenuItem onSelect={onLiteReset} className="rounded-[10px]"><Gauge className="size-4" />{t.shell.liteReset}</DropdownMenuItem>}
          {onTour && !live && <DropdownMenuItem onSelect={onTour} className="rounded-[10px]"><Presentation className="size-4" />{t.shell.tour}</DropdownMenuItem>}
          {onChangePassword && <DropdownMenuItem onSelect={onChangePassword} className="rounded-[10px]"><KeyRound className="size-4" />{t.shell.changePassword}</DropdownMenuItem>}
          <DropdownMenuItem onSelect={onLogout} className="rounded-[10px]"><LogOut className="size-4" />{t.shell.signOut}</DropdownMenuItem>
          {onLogoutAll && <DropdownMenuItem onSelect={onLogoutAll} className="rounded-[10px]"><MonitorX className="size-4" />{t.shell.logoutAll}</DropdownMenuItem>}
        </DropdownMenuContent>
      </DropdownMenu>
    </Panel>
  )
}
