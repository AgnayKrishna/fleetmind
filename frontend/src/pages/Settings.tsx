// Company settings (company admin only): company details for invoices, pricing rates and the dispatcher approval
// limit, Ask me first per kind of AI action, the daily limit for Claude, Telegram on/off and the daily summary time, and the users and roles.
// GET/POST /api/settings, GET /api/telegram; users: components/Users.tsx. The server checks the role again on every save.
import { useEffect, useState, type ReactNode } from 'react'
import { toast } from 'sonner'
import { pick, t } from '@/i18n'
import { api } from '@/lib/api'
import { RATE_FIELDS } from '@/lib/fleet'
import type { FleetState } from '@/lib/types'
import { cn } from '@/lib/utils'
import { Btn, Panel } from '@/components/fm'
import { AiToday } from '@/components/AiCosts'
import { AuditLog } from '@/components/AuditLog'
import { DataPrivacy } from '@/components/DataPrivacy'
import { SetupCard } from '@/components/SetupNotice'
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

  if (err && !s) return <Panel className="p-4 text-[13px] text-act-text">{t.settings.cantLoad(err)}</Panel>
  if (!s) return <p className="p-4 text-[13px] text-muted-ink">{t.common.loading}</p>
  const set = (k: string) => (e: { target: { value: string } }) => setDraft(d => ({ ...d, [k]: e.target.value }))
  const m = t.settings
  const kinds = state.action_kinds ?? {}
  const askFirst = new Set(s.ask_first)
  const detailKeys = ['company_name', 'company_address', 'company_reg_no', 'company_vat_no']
  const detailsChanged = detailKeys.some(k => (draft[k] ?? '') !== String(s[k] ?? ''))
  const rateKeys = [...RATE_FIELDS.map(r => r.key), 'approval_limit_eur']
  const ratesChanged = rateKeys.filter(k => draft[k] !== '' && Number(draft[k]) !== Number(s[k]))

  return (
    <div className="grid min-h-0 flex-1 auto-rows-min grid-cols-[minmax(0,1fr)] gap-5 overflow-y-auto pb-2 lg:grid-cols-2">
      <div className="flex flex-wrap items-baseline gap-3 lg:col-span-2">
        <h1 className="text-[22px] font-extrabold">{m.title}</h1>
        <span className="text-[13px] text-muted-ink">{m.onlyYou}</span>
      </div>

      <SetupCard state={state} />

      <Section title={m.details} help={m.detailsHelp}>
        <div className="grid gap-3 sm:grid-cols-2">
          <Field label={m.companyName}><input className={field} value={draft.company_name ?? ''} onChange={set('company_name')} maxLength={80} /></Field>
          <Field label={m.regNo} hint={m.regHint}><input className={field} value={draft.company_reg_no ?? ''} onChange={set('company_reg_no')} maxLength={20} /></Field>
          <Field label={m.address}><input className={field} value={draft.company_address ?? ''} onChange={set('company_address')} maxLength={200} /></Field>
          <Field label={m.vatNo} hint={m.vatHint}><input className={field} value={draft.company_vat_no ?? ''} onChange={set('company_vat_no')} maxLength={20} /></Field>
        </div>
        <Btn tone="primary" className="self-end" disabled={!detailsChanged || busy === 'details'}
          onClick={() => save('details', Object.fromEntries(detailKeys.map(k => [k, draft[k] ?? ''])), m.detailsSaved)}>
          {busy === 'details' ? t.common.saving : m.saveDetails}</Btn>
      </Section>

      <Section title={m.pricing} help={m.pricingHelp}>
        <div className="grid gap-3 sm:grid-cols-2">
          {RATE_FIELDS.map(r => (
            <Field key={r.key} label={t.common.rates[r.key]}>
              <input type="number" step={r.step} min={0} className={field} value={draft[r.key] ?? ''} onChange={set(r.key)} />
            </Field>
          ))}
          <Field label={m.limit}>
            <input type="number" step={10} min={0} max={100000} className={field} value={draft.approval_limit_eur ?? ''} onChange={set('approval_limit_eur')} />
          </Field>
        </div>
        <Btn tone="primary" className="self-end" disabled={!ratesChanged.length || busy === 'rates'}
          onClick={() => save('rates', Object.fromEntries(ratesChanged.map(k => [k, Number(draft[k])])), m.pricingSaved)}>
          {busy === 'rates' ? t.common.saving : m.savePricing}</Btn>
      </Section>

      <Section title={m.askFirst} help={m.askHelp}>
        <ul className="flex flex-col gap-1">
          {Object.entries(kinds).map(([k, english]) => [k, pick(t.common.kind, k) ?? english]).map(([k, label]) => (
            <li key={k}>
              <label className="flex min-h-11 cursor-pointer items-center justify-between gap-3 rounded-[12px] px-2 hover:bg-chip">
                <span className="text-[14px] font-bold">{label}</span>
                <input type="checkbox" role="switch" aria-label={m.askFor(label)} checked={askFirst.has(k)} disabled={busy === 'ask'}
                  onChange={e => save('ask', { ask_first: e.target.checked ? [...askFirst, k] : [...askFirst].filter(x => x !== k) },
                    e.target.checked ? m.asksFirst(label) : m.onItsOwn(label))}
                  className="size-5 accent-[var(--fm-amber)]" />
              </label>
            </li>
          ))}
        </ul>
      </Section>

      <Section title={m.claude} help={m.claudeHelp}>
        {!s.ai_on && (
          <p className="rounded-[12px] bg-watch-tint p-3 text-[13px] text-watch-text">
            {m.claudeOff}
          </p>
        )}
        <div className="flex flex-wrap items-end gap-3">
          <Field label={m.daily} hint={m.dailyHint(s.ai_max_cap_usd)}>
            <input type="number" step="any" min={0} max={s.ai_max_cap_usd} className={cn(field, 'w-36')} value={draft.ai_daily_cap_usd ?? ''} onChange={set('ai_daily_cap_usd')} />
          </Field>
          <Btn disabled={!draft.ai_daily_cap_usd || Number(draft.ai_daily_cap_usd) === s.ai_daily_cap_usd || busy === 'ai'}
            onClick={() => save('ai', { ai_daily_cap_usd: Number(draft.ai_daily_cap_usd) }, Number(draft.ai_daily_cap_usd) ? m.limitSaved : m.claudeIsOff)}>
            {m.saveLimit}</Btn>
        </div>
        <AiToday cap={s.ai_daily_cap_usd} />
      </Section>

      <Section title={m.telegram} help={m.telegramHelp}>
        {tg && !tg.enabled && (
          <p className="rounded-[12px] bg-watch-tint p-3 text-[13px] text-watch-text">
            {m.botOff}
          </p>
        )}
        <label className="flex min-h-11 items-center justify-between gap-3 rounded-[12px] px-2 hover:bg-chip">
          <span className="text-[14px] font-bold">{m.telegramFor}</span>
          <input type="checkbox" role="switch" aria-label={m.telegramFor} checked={!!s.telegram_on} disabled={busy === 'tg'}
            onChange={e => save('tg', { telegram_on: e.target.checked }, e.target.checked ? m.telegramOn : m.telegramOff)}
            className="size-5 accent-[var(--fm-amber)]" />
        </label>
        <div className="flex flex-wrap items-end gap-3">
          <Field label={m.summaryAt}>
            <input type="time" className={cn(field, 'w-36')} value={draft.telegram_summary_at ?? ''} onChange={set('telegram_summary_at')} />
          </Field>
          <Btn disabled={!draft.telegram_summary_at || draft.telegram_summary_at === s.telegram_summary_at || busy === 'tgtime'}
            onClick={() => save('tgtime', { telegram_summary_at: draft.telegram_summary_at }, m.summarySaved(draft.telegram_summary_at))}>
            {m.saveTime}</Btn>
        </div>
        {tg && tg.linked.length > 0 && <p className="text-[13px] text-muted-ink">{m.connected(tg.linked.join(', '))}</p>}
      </Section>

      <Section title={m.trackers} help={m.trackersHelp} className="lg:col-span-2">
        <Trackers state={state} />
      </Section>

      <Section title={m.users} help={m.usersHelp} className="lg:col-span-2">
        <Users key={people} state={state} me={me} />
      </Section>

      <DataPrivacy onDeleted={() => setPeople(n => n + 1)} />

      <AuditLog />
      <SystemLine />
    </div>
  )
}
