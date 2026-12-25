// Company settings (company admin only): company details for invoices, pricing rates and the dispatcher approval
// limit, Ask me first per kind of AI action, the daily limit for Claude, Telegram on/off and the daily summary time, and the users and roles.
// GET/POST /api/settings, GET /api/telegram; users: components/Users.tsx. The server checks the role again on every save.
import { useEffect, useState, type ReactNode } from 'react'
import { toast } from 'sonner'
import { api } from '@/lib/api'
import { RATE_FIELDS } from '@/lib/fleet'
import type { FleetState } from '@/lib/types'
import { cn } from '@/lib/utils'
import { Btn, Panel } from '@/components/fm'
import { AiToday } from '@/components/AiCosts'
import { AuditLog } from '@/components/AuditLog'
import { DataPrivacy } from '@/components/DataPrivacy'
import { SystemLine } from '@/components/StatusPage'
import { Trackers } from '@/components/Trackers'
import { Users } from '@/components/Users'

type Settings = Record<string, unknown> & {
  company_name: string; company_address: string; company_reg_no: string; company_vat_no: string
  approval_limit_eur: number; ask_first: string[]; telegram_on: boolean; telegram_summary_at: string
  ai_daily_cap_usd: number; ai_max_cap_usd: number; ai_on: boolean
}
interface Telegram { enabled: boolean; linked: string[]; company_on: boolean; summary_at: string }

const field = 'min-h-10 w-full rounded-[12px] border border-line bg-chip px-3 text-[14px] text-ink outline-none focus-visible:border-amber disabled:opacity-60'

function Section({ title, help, children, className }: { title: string; help?: string; children: ReactNode; className?: string }) {
  return (
    <Panel aria-label={title} className={cn('flex flex-col gap-3 rounded-[18px] bg-[var(--fm-solid)] p-5', className)}>
      <div>
        <h2 className="text-[18px] font-extrabold">{title}</h2>
        {help && <p className="mt-0.5 text-[13px] text-muted-ink">{help}</p>}
      </div>
      {children}
    </Panel>
  )
}

function Field({ label, children, hint }: { label: string; children: ReactNode; hint?: string }) {
  return (
    <label className="flex flex-col gap-1 text-[13px] font-bold">{label}{children}
      {hint && <span className="text-[12px] font-normal text-muted-ink">{hint}</span>}
    </label>
  )
}

export function SettingsPage({ state, me }: { state: FleetState; me: string }) {
  const [s, setS] = useState<Settings | null>(null)
  const [draft, setDraft] = useState<Record<string, string>>({})
  const [tg, setTg] = useState<Telegram | null>(null)
  const [busy, setBusy] = useState<string | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const [people, setPeople] = useState(0)          // counts deleted drivers: the list of users is read again

  function load(d: Settings) {
    setS(d)
    setDraft(Object.fromEntries(Object.entries(d).filter(([, v]) => typeof v === 'string' || typeof v === 'number').map(([k, v]) => [k, String(v)])))
  }
  useEffect(() => {
    api<{ settings: Settings }>('/api/settings').then(d => load(d.settings)).catch(e => setErr(e instanceof Error ? e.message : String(e)))
    api<Telegram>('/api/telegram').then(setTg).catch(() => setTg(null))
  }, [])

  async function save(what: string, body: Record<string, unknown>, done: string) {
    setBusy(what); setErr(null)
    try {
      const d = await api<{ settings: Settings }>('/api/settings', body)
      load(d.settings)
      toast.success(done)
      return true
    } catch (e) { const m = e instanceof Error ? e.message : String(e); setErr(m); toast.error(m); return false }
    finally { setBusy(null) }
  }

  if (err && !s) return <Panel className="p-4 text-[13px] text-act-text">Couldn't load the settings: {err}</Panel>
  if (!s) return <p className="p-4 text-[13px] text-muted-ink">Loading…</p>
  const set = (k: string) => (e: { target: { value: string } }) => setDraft(d => ({ ...d, [k]: e.target.value }))
  const kinds = state.action_kinds ?? {}
  const askFirst = new Set(s.ask_first)
  const detailKeys = ['company_name', 'company_address', 'company_reg_no', 'company_vat_no']
  const detailsChanged = detailKeys.some(k => (draft[k] ?? '') !== String(s[k] ?? ''))
  const rateKeys = [...RATE_FIELDS.map(r => r.key), 'approval_limit_eur']
  const ratesChanged = rateKeys.filter(k => draft[k] !== '' && Number(draft[k]) !== Number(s[k]))

  return (
    <div className="grid min-h-0 flex-1 auto-rows-min gap-5 overflow-y-auto pb-2 lg:grid-cols-2">
      <div className="flex flex-wrap items-baseline gap-3 lg:col-span-2">
        <h1 className="text-[22px] font-extrabold">Company settings</h1>
        <span className="text-[13px] text-muted-ink">Only you, the company admin, can see and change these.</span>
      </div>

      <Section title="Company details" help="Printed on invoices.">
        <div className="grid gap-3 sm:grid-cols-2">
          <Field label="Company name"><input className={field} value={draft.company_name ?? ''} onChange={set('company_name')} maxLength={80} /></Field>
          <Field label="Registration number" hint="Like 40003012345"><input className={field} value={draft.company_reg_no ?? ''} onChange={set('company_reg_no')} maxLength={20} /></Field>
          <Field label="Address"><input className={field} value={draft.company_address ?? ''} onChange={set('company_address')} maxLength={200} /></Field>
          <Field label="VAT number" hint="Latvian: LV and 11 digits"><input className={field} value={draft.company_vat_no ?? ''} onChange={set('company_vat_no')} maxLength={20} /></Field>
        </div>
        <Btn tone="primary" className="self-end" disabled={!detailsChanged || busy === 'details'}
          onClick={() => save('details', Object.fromEntries(detailKeys.map(k => [k, draft[k] ?? ''])), 'Company details saved')}>
          {busy === 'details' ? 'Saving…' : 'Save details'}</Btn>
      </Section>

      <Section title="Pricing and approvals" help="Rates used for quotes. Dispatchers approve changes up to the approval limit; bigger ones come to you.">
        <div className="grid gap-3 sm:grid-cols-2">
          {RATE_FIELDS.map(r => (
            <Field key={r.key} label={r.label}>
              <input type="number" step={r.step} min={0} className={field} value={draft[r.key] ?? ''} onChange={set(r.key)} />
            </Field>
          ))}
          <Field label="Dispatcher approval limit, €">
            <input type="number" step={10} min={0} max={100000} className={field} value={draft.approval_limit_eur ?? ''} onChange={set('approval_limit_eur')} />
          </Field>
        </div>
        <Btn tone="primary" className="self-end" disabled={!ratesChanged.length || busy === 'rates'}
          onClick={() => save('rates', Object.fromEntries(ratesChanged.map(k => [k, Number(draft[k])])), 'Pricing saved')}>
          {busy === 'rates' ? 'Saving…' : 'Save pricing'}</Btn>
      </Section>

      <Section title="Ask me first" help="Kinds of AI action that wait for a person's approval instead of being applied on their own.">
        <ul className="flex flex-col gap-1">
          {Object.entries(kinds).map(([k, label]) => (
            <li key={k}>
              <label className="flex min-h-11 cursor-pointer items-center justify-between gap-3 rounded-[12px] px-2 hover:bg-chip">
                <span className="text-[14px] font-bold">{label}</span>
                <input type="checkbox" role="switch" aria-label={`Ask me first: ${label}`} checked={askFirst.has(k)} disabled={busy === 'ask'}
                  onChange={e => save('ask', { ask_first: e.target.checked ? [...askFirst, k] : [...askFirst].filter(x => x !== k) },
                    `${label}: ${e.target.checked ? 'asks you first' : 'applied on its own when low risk'}`)}
                  className="size-5 accent-[var(--fm-amber)]" />
              </label>
            </li>
          ))}
        </ul>
      </Section>

      <Section title="Claude for exceptions" help="Breakdowns, conflicts and order messages the rules can't read completely. The rules decide everything else, and also when Claude is off or the limit is reached.">
        {!s.ai_on && (
          <p className="rounded-[12px] bg-watch-tint p-3 text-[13px] text-watch-text">
            Claude isn't connected on this server, so the rules decide everything. Your limit is saved and applies once it is.
          </p>
        )}
        <div className="flex flex-wrap items-end gap-3">
          <Field label="Daily limit, $" hint={`0 = off, at most ${s.ai_max_cap_usd}`}>
            <input type="number" step="any" min={0} max={s.ai_max_cap_usd} className={cn(field, 'w-36')} value={draft.ai_daily_cap_usd ?? ''} onChange={set('ai_daily_cap_usd')} />
          </Field>
          <Btn disabled={!draft.ai_daily_cap_usd || Number(draft.ai_daily_cap_usd) === s.ai_daily_cap_usd || busy === 'ai'}
            onClick={() => save('ai', { ai_daily_cap_usd: Number(draft.ai_daily_cap_usd) }, Number(draft.ai_daily_cap_usd) ? 'Daily limit saved' : 'Claude is off for your company')}>
            Save limit</Btn>
        </div>
        <AiToday cap={s.ai_daily_cap_usd} />
      </Section>

      <Section title="Telegram" help="Drivers can see their job and report progress; you get a daily summary. No prices or costs are sent.">
        {tg && !tg.enabled && (
          <p className="rounded-[12px] bg-watch-tint p-3 text-[13px] text-watch-text">
            The Telegram bot isn't running on this server (it needs TELEGRAM_ENABLED and TELEGRAM_BOT_TOKEN). Your choices are saved and apply once it runs.
          </p>
        )}
        <label className="flex min-h-11 items-center justify-between gap-3 rounded-[12px] px-2 hover:bg-chip">
          <span className="text-[14px] font-bold">Telegram for this company</span>
          <input type="checkbox" role="switch" aria-label="Telegram for this company" checked={!!s.telegram_on} disabled={busy === 'tg'}
            onChange={e => save('tg', { telegram_on: e.target.checked }, `Telegram ${e.target.checked ? 'on' : 'off'}`)}
            className="size-5 accent-[var(--fm-amber)]" />
        </label>
        <div className="flex flex-wrap items-end gap-3">
          <Field label="Daily summary at (UTC)">
            <input type="time" className={cn(field, 'w-36')} value={draft.telegram_summary_at ?? ''} onChange={set('telegram_summary_at')} />
          </Field>
          <Btn disabled={!draft.telegram_summary_at || draft.telegram_summary_at === s.telegram_summary_at || busy === 'tgtime'}
            onClick={() => save('tgtime', { telegram_summary_at: draft.telegram_summary_at }, `Daily summary at ${draft.telegram_summary_at} UTC`)}>
            Save time</Btn>
        </div>
        {tg && tg.linked.length > 0 && <p className="text-[13px] text-muted-ink">Connected: {tg.linked.join(', ')}</p>}
      </Section>

      <Section title="GPS trackers" help="Where the positions of your vehicles come from." className="lg:col-span-2">
        <Trackers state={state} />
      </Section>

      <Section title="Users and roles" help="Who can sign in to your company, and with which role." className="lg:col-span-2">
        <Users key={people} state={state} me={me} />
      </Section>

      <DataPrivacy onDeleted={() => setPeople(n => n + 1)} />

      <AuditLog />
      <SystemLine />
    </div>
  )
}
