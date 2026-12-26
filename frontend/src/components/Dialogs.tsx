import { useEffect, useState, type ReactNode } from 'react'
import { Copy } from 'lucide-react'
import { toast } from 'sonner'
import { t, tr } from '@/i18n'
import { Dialog, DialogContent, DialogDescription, DialogTitle } from '@/components/ui/dialog'
import { TEAM, eur } from '@/lib/fleet'
import type { Approval, User } from '@/lib/types'
import { cn } from '@/lib/utils'
import { PasswordForm } from './ChangePassword'
import { Badge, Btn } from './fm'

const box = 'glass max-w-[520px] rounded-[22px] border-0 p-6 text-ink sm:max-w-[520px]'

export function ApprovalDialog({ approval, onClose, onDecide }: {
  approval: Approval | null
  onClose: () => void
  onDecide: (a: Approval, optionId: string, approve: boolean) => Promise<void>
}) {
  const [opt, setOpt] = useState<string>('')
  const [busy, setBusy] = useState(false)
  useEffect(() => { if (approval) setOpt(approval.recommended) }, [approval])
  if (!approval) return null
  const a = approval
  const estimated = a.options.some(o => o.cost_state === 'estimate')
  const unknown = !estimated && a.options.some(o => o.cost_state === 'unknown')
  return (
    <Dialog open onOpenChange={o => { if (!o) onClose() }}>
      <DialogContent className={box}>
        <DialogTitle className="text-[20px] font-extrabold tracking-[-0.3px]">{tr(a.title)}</DialogTitle>
        <DialogDescription className="text-[14px] leading-[1.5] text-muted-ink">{tr(a.summary)}</DialogDescription>
        {unknown ? <div><Badge tone="watch">{t.shell.costUnknown}</Badge></div>
          : a.cost_eur != null && <div><Badge tone="neutral" className="whitespace-normal">{(estimated ? t.shell.costEstimate : t.shell.costUpTo)(eur(a.cost_eur))}</Badge></div>}
        <fieldset className="flex flex-col gap-2" disabled={!a.can_decide || busy}>
          <legend className="sr-only">{t.shell.options}</legend>
          {a.options.map(o => (
            <label key={o.id} className={cn('flex cursor-pointer gap-3 rounded-[16px] border p-3',
              opt === o.id ? 'border-amber bg-amber-tint/50' : 'border-line hover:bg-chip')}>
              <input type="radio" name="opt" value={o.id} checked={opt === o.id} onChange={() => setOpt(o.id)} className="mt-1 accent-[var(--fm-amber)]" />
              <span className="min-w-0">
                <span className="flex flex-wrap items-center gap-2 text-[15px] font-bold">{tr(o.label)}
                  {o.id === a.recommended && <Badge tone="amber">{t.shell.recommended}</Badge>}</span>
                {o.detail && <span className="block text-[13px] text-muted-ink">{tr(o.detail)}</span>}
                {o.cost_state === 'unknown' ? <span className="block text-[13px] text-muted-ink">{t.shell.costUnknown}</span>
                  : o.cost_state && o.cost_eur != null && <span className="block text-[13px] text-muted-ink">{t.shell.costAbout(eur(o.cost_eur))}</span>}
              </span>
            </label>
          ))}
        </fieldset>
        {Object.keys(a.notes || {}).length > 0 && (
          <details className="text-[13px] text-muted-ink">
            <summary className="cursor-pointer font-bold text-ink">{t.shell.teamSaid}</summary>
            <ul className="mt-2 flex flex-col gap-1.5">
              {Object.entries(a.notes).map(([agent, note]) => (
                <li key={agent}><b className="text-ink">{TEAM.find(m => m.agent === agent)?.name ?? agent}:</b> {tr(note)}</li>
              ))}
            </ul>
          </details>
        )}
        {a.can_decide ? (
          <div className="flex gap-2.5">
            <Btn size="lg" disabled={busy} onClick={async () => { setBusy(true); try { await onDecide(a, opt, false) } finally { setBusy(false) } }}>{t.shell.reject}</Btn>
            <Btn tone="primary" size="lg" className="min-w-0 flex-1 py-2 whitespace-normal" disabled={busy}
              onClick={async () => { setBusy(true); try { await onDecide(a, opt, true) } finally { setBusy(false) } }}>
              {t.shell.approve(tr(a.options.find(o => o.id === opt)?.label ?? '') || t.shell.recommendedOption)}
            </Btn>
          </div>
        ) : <p className="rounded-[14px] bg-chip p-3 text-[13px] font-semibold">{tr(a.blocked_reason ?? '')}</p>}
      </DialogContent>
    </Dialog>
  )
}

/** A small form. An error from onSubmit is shown in it; onSubmit closes the dialog itself. */
export function FormDialog({ title, help, submit, danger, onClose, onSubmit, children }: {
  title: string
  help: string
  submit: string
  danger?: boolean
  onClose: () => void
  onSubmit: () => Promise<void>
  children?: ReactNode
}) {
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState<string | null>(null)
  return (
    <Dialog open onOpenChange={o => { if (!o && !busy) onClose() }}>
      <DialogContent className={box}>
        <DialogTitle className="pr-8 text-[20px] leading-tight font-extrabold tracking-[-0.3px] break-words">{title}</DialogTitle>
        <DialogDescription className="text-[14px] leading-[1.5] text-muted-ink">{help}</DialogDescription>
        <form className="flex flex-col gap-3" onSubmit={async e => {
          e.preventDefault()
          setBusy(true)
          setErr(null)
          try { await onSubmit() } catch (x) { setErr(x instanceof Error ? x.message : String(x)) } finally { setBusy(false) }
        }}>
          {children}
          {err && <p role="alert" className="text-[13px] font-semibold text-act-text">{err}</p>}
          <div className="mt-1 flex flex-wrap gap-2.5">
            <Btn type="button" size="lg" disabled={busy} onClick={onClose}>{t.common.cancel}</Btn>
            <Btn type="submit" tone={danger ? 'danger' : 'primary'} size="lg" className="flex-1 py-2 whitespace-normal" disabled={busy}>{submit}</Btn>
          </div>
        </form>
      </DialogContent>
    </Dialog>
  )
}

export function ConfirmDialog({ confirm, onConfirm, ...p }: {
  title: string; help: string; confirm: string; danger?: boolean; onClose: () => void; onConfirm: () => Promise<void>
}) {
  return <FormDialog {...p} submit={confirm} onSubmit={onConfirm} />
}

export interface NewPassword { name: string; username: string; password: string }

/** Shown once: the server keeps only a hash. A click beside it doesn't close it, so it isn't lost by accident. */
export function TemporaryPasswordDialog({ name, username, password, onClose }: NewPassword & { onClose: () => void }) {
  const [copied, setCopied] = useState(false)
  return (
    <Dialog open onOpenChange={o => { if (!o) onClose() }}>
      <DialogContent className={box} onInteractOutside={e => e.preventDefault()} onEscapeKeyDown={e => e.preventDefault()}>
        <DialogTitle className="pr-8 text-[20px] leading-tight font-extrabold tracking-[-0.3px] break-words">{t.shell.temporaryFor(name)}</DialogTitle>
        <DialogDescription className="text-[14px] leading-[1.5] text-muted-ink">
          {t.shell.temporaryHelp}
        </DialogDescription>
        <dl className="rounded-[14px] bg-chip p-4 text-[14px]">
          <dt className="text-[13px] text-muted-ink">{t.shell.username}</dt>
          <dd className="font-bold break-all select-all">{username}</dd>
          <dt className="mt-2 text-[13px] text-muted-ink">{t.shell.temporaryPassword}</dt>
          <dd className="font-mono text-[20px] font-bold break-all select-all">{password}</dd>
        </dl>
        <div className="flex flex-wrap gap-2.5">
          <Btn size="lg" onClick={async () => {
            try { await navigator.clipboard.writeText(password); setCopied(true) }
            catch { toast.error(t.shell.cantCopyPassword) }
          }}><Copy className="size-4" />{copied ? t.common.copied : t.shell.copyPassword}</Btn>
          <Btn tone="primary" size="lg" className="flex-1" onClick={onClose}>{t.common.done}</Btn>
        </div>
      </DialogContent>
    </Dialog>
  )
}

export interface TelegramCode { name: string; code: string; valid_min: number; link: string | null }

export function TelegramCodeDialog({ name, code, valid_min, link, onClose }: TelegramCode & { onClose: () => void }) {
  const [copied, setCopied] = useState(false)
  const text = link ?? `/start ${code}`
  return (
    <Dialog open onOpenChange={o => { if (!o) onClose() }}>
      <DialogContent className={box} onInteractOutside={e => e.preventDefault()}>
        <DialogTitle className="pr-8 text-[20px] leading-tight font-extrabold tracking-[-0.3px] break-words">{t.shell.telegramFor(name)}</DialogTitle>
        <DialogDescription className="text-[14px] leading-[1.5] text-muted-ink">
          {link ? t.shell.telegramLink(valid_min) : t.shell.telegramText(valid_min)}
        </DialogDescription>
        <div className="flex flex-col gap-2 rounded-[14px] bg-chip p-4">
          <span className="font-mono text-[20px] font-bold break-all select-all">/start {code}</span>
          {link && <span className="text-[13px] break-all select-all">{link}</span>}
        </div>
        <div className="flex flex-wrap gap-2.5">
          <Btn size="lg" onClick={async () => {
            try { await navigator.clipboard.writeText(text); setCopied(true) }
            catch { toast.error(t.shell.cantCopyText) }
          }}><Copy className="size-4" />{copied ? t.common.copied : link ? t.shell.copyLink : t.shell.copyText}</Btn>
          <Btn tone="primary" size="lg" className="flex-1" onClick={onClose}>{t.common.done}</Btn>
        </div>
      </DialogContent>
    </Dialog>
  )
}

export function ChangePasswordDialog({ user, onClose, onDone }: { user: User; onClose: () => void; onDone: (u: User) => void }) {
  return (
    <Dialog open onOpenChange={o => { if (!o) onClose() }}>
      <DialogContent className={box}>
        <DialogTitle className="text-[20px] font-extrabold tracking-[-0.3px]">{t.password.title}</DialogTitle>
        <DialogDescription className="text-[14px] text-muted-ink">{t.password.help}</DialogDescription>
        <PasswordForm user={user} onDone={onDone} onCancel={onClose} />
      </DialogContent>
    </Dialog>
  )
}

export function LogoutAllDialog({ onClose, onConfirm }: { onClose: () => void; onConfirm: () => Promise<void> }) {
  const [busy, setBusy] = useState(false)
  return (
    <Dialog open onOpenChange={o => { if (!o) onClose() }}>
      <DialogContent className={box}>
        <DialogTitle className="text-[20px] font-extrabold tracking-[-0.3px]">{t.shell.logoutAllAsk}</DialogTitle>
        <DialogDescription className="text-[14px] leading-[1.5] text-muted-ink">
          {t.shell.logoutAllHelp}
        </DialogDescription>
        <div className="flex gap-2.5">
          <Btn size="lg" disabled={busy} onClick={onClose}>{t.common.cancel}</Btn>
          <Btn tone="primary" size="lg" className="flex-1" disabled={busy}
            onClick={async () => { setBusy(true); try { await onConfirm() } finally { setBusy(false) } }}>{t.shell.logoutAll}</Btn>
        </div>
      </DialogContent>
    </Dialog>
  )
}

export function MessageDialog({ vehicle, driver, onClose, onSend }: {
  vehicle: string | null
  driver: string
  onClose: () => void
  onSend: (text: string) => Promise<void>
}) {
  const [text, setText] = useState('')
  const [busy, setBusy] = useState(false)
  if (!vehicle) return null
  return (
    <Dialog open onOpenChange={o => { if (!o) onClose() }}>
      <DialogContent className={box}>
        <DialogTitle className="text-[20px] font-extrabold tracking-[-0.3px]">{t.shell.messageTo(driver)}</DialogTitle>
        <DialogDescription className="text-[13px] text-muted-ink">{t.shell.messageHelp(vehicle)}</DialogDescription>
        <form className="flex flex-col gap-3" onSubmit={async e => {
          e.preventDefault()
          if (!text.trim()) return
          setBusy(true)
          try { await onSend(text.trim()); setText('') } finally { setBusy(false) }
        }}>
          <textarea value={text} onChange={e => setText(e.target.value)} rows={3} maxLength={500} autoFocus
            placeholder={t.shell.messageExample} aria-label={t.shell.messageTo(driver)}
            className="rounded-[14px] border border-line bg-chip p-3 text-[15px] text-ink outline-none focus-visible:border-amber" />
          <Btn tone="primary" size="lg" type="submit" disabled={busy || !text.trim()}>{t.shell.sendTo(driver.split(' ')[0])}</Btn>
        </form>
      </DialogContent>
    </Dialog>
  )
}
