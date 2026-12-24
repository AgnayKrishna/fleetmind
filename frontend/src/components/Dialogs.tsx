import { useEffect, useState, type ReactNode } from 'react'
import { Copy } from 'lucide-react'
import { toast } from 'sonner'
import { Dialog, DialogContent, DialogDescription, DialogTitle } from '@/components/ui/dialog'
import { TEAM, eur } from '@/lib/fleet'
import type { Approval, User } from '@/lib/types'
import { cn } from '@/lib/utils'
import { PASSWORD_TEXT, PasswordForm } from './ChangePassword'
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
  return (
    <Dialog open onOpenChange={o => { if (!o) onClose() }}>
      <DialogContent className={box}>
        <DialogTitle className="text-[20px] font-extrabold tracking-[-0.3px]">{a.title}</DialogTitle>
        <DialogDescription className="text-[14px] leading-[1.5] text-muted-ink">{a.summary}</DialogDescription>
        {a.cost_eur != null && <div><Badge tone="neutral">Cost impact up to {eur(a.cost_eur)}</Badge></div>}
        <fieldset className="flex flex-col gap-2" disabled={!a.can_decide || busy}>
          <legend className="sr-only">Options</legend>
          {a.options.map(o => (
            <label key={o.id} className={cn('flex cursor-pointer gap-3 rounded-[16px] border p-3',
              opt === o.id ? 'border-amber bg-amber-tint/50' : 'border-line hover:bg-chip')}>
              <input type="radio" name="opt" value={o.id} checked={opt === o.id} onChange={() => setOpt(o.id)} className="mt-1 accent-[var(--fm-amber)]" />
              <span className="min-w-0">
                <span className="flex flex-wrap items-center gap-2 text-[15px] font-bold">{o.label}
                  {o.id === a.recommended && <Badge tone="amber">Recommended</Badge>}</span>
                {o.detail && <span className="block text-[13px] text-muted-ink">{o.detail}</span>}
              </span>
            </label>
          ))}
        </fieldset>
        {Object.keys(a.notes || {}).length > 0 && (
          <details className="text-[13px] text-muted-ink">
            <summary className="cursor-pointer font-bold text-ink">What the AI team said</summary>
            <ul className="mt-2 flex flex-col gap-1.5">
              {Object.entries(a.notes).map(([agent, note]) => (
                <li key={agent}><b className="text-ink">{TEAM.find(t => t.agent === agent)?.name ?? agent}:</b> {note}</li>
              ))}
            </ul>
          </details>
        )}
        {a.can_decide ? (
          <div className="flex gap-2.5">
            <Btn size="lg" disabled={busy} onClick={async () => { setBusy(true); try { await onDecide(a, opt, false) } finally { setBusy(false) } }}>Reject</Btn>
            <Btn tone="primary" size="lg" className="flex-1" disabled={busy}
              onClick={async () => { setBusy(true); try { await onDecide(a, opt, true) } finally { setBusy(false) } }}>
              Approve: {a.options.find(o => o.id === opt)?.label ?? 'recommended'}
            </Btn>
          </div>
        ) : <p className="rounded-[14px] bg-chip p-3 text-[13px] font-semibold">{a.blocked_reason}</p>}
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
      <DialogContent className={cn(box, 'max-h-full overflow-y-auto')}>
        <DialogTitle className="pr-6 text-[20px] leading-tight font-extrabold tracking-[-0.3px] break-words">{title}</DialogTitle>
        <DialogDescription className="text-[14px] leading-[1.5] text-muted-ink">{help}</DialogDescription>
        <form className="flex flex-col gap-3" onSubmit={async e => {
          e.preventDefault()
          setBusy(true)
          setErr(null)
          try { await onSubmit() } catch (x) { setErr(x instanceof Error ? x.message : String(x)) } finally { setBusy(false) }
        }}>
          {children}
          {err && <p role="alert" className="text-[13px] font-semibold text-act-text">{err}</p>}
          <div className="mt-1 flex gap-2.5">
            <Btn type="button" size="lg" disabled={busy} onClick={onClose}>Cancel</Btn>
            <Btn type="submit" tone={danger ? 'danger' : 'primary'} size="lg" className="flex-1" disabled={busy}>{submit}</Btn>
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
        <DialogTitle className="pr-6 text-[20px] leading-tight font-extrabold tracking-[-0.3px] break-words">Temporary password for {name}</DialogTitle>
        <DialogDescription className="text-[14px] leading-[1.5] text-muted-ink">
          Give it to them yourself. It is shown only now. They choose their own password when they sign in.
        </DialogDescription>
        <dl className="rounded-[14px] bg-chip p-4 text-[14px]">
          <dt className="text-[13px] text-muted-ink">Username</dt>
          <dd className="font-bold break-all select-all">{username}</dd>
          <dt className="mt-2 text-[13px] text-muted-ink">Temporary password</dt>
          <dd className="font-mono text-[20px] font-bold break-all select-all">{password}</dd>
        </dl>
        <div className="flex flex-wrap gap-2.5">
          <Btn size="lg" onClick={async () => {
            try { await navigator.clipboard.writeText(password); setCopied(true) }
            catch { toast.error('Couldn’t copy it. Select the password and copy it yourself.') }
          }}><Copy className="size-4" />{copied ? 'Copied' : 'Copy password'}</Btn>
          <Btn tone="primary" size="lg" className="flex-1" onClick={onClose}>Done</Btn>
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
        <DialogTitle className="pr-6 text-[20px] leading-tight font-extrabold tracking-[-0.3px] break-words">Telegram code for {name}</DialogTitle>
        <DialogDescription className="text-[14px] leading-[1.5] text-muted-ink">
          Give it only to them. They {link ? 'open this link on their phone, or send the text to the bot' : 'send this text to the FleetMind bot'} within {valid_min} minutes. It works once.
        </DialogDescription>
        <div className="flex flex-col gap-2 rounded-[14px] bg-chip p-4">
          <span className="font-mono text-[20px] font-bold break-all select-all">/start {code}</span>
          {link && <span className="text-[13px] break-all select-all">{link}</span>}
        </div>
        <div className="flex flex-wrap gap-2.5">
          <Btn size="lg" onClick={async () => {
            try { await navigator.clipboard.writeText(text); setCopied(true) }
            catch { toast.error('Couldn’t copy it. Select the text and copy it yourself.') }
          }}><Copy className="size-4" />{copied ? 'Copied' : link ? 'Copy link' : 'Copy text'}</Btn>
          <Btn tone="primary" size="lg" className="flex-1" onClick={onClose}>Done</Btn>
        </div>
      </DialogContent>
    </Dialog>
  )
}

export function ChangePasswordDialog({ user, onClose, onDone }: { user: User; onClose: () => void; onDone: (u: User) => void }) {
  return (
    <Dialog open onOpenChange={o => { if (!o) onClose() }}>
      <DialogContent className={box}>
        <DialogTitle className="text-[20px] font-extrabold tracking-[-0.3px]">{PASSWORD_TEXT.title}</DialogTitle>
        <DialogDescription className="text-[14px] text-muted-ink">{PASSWORD_TEXT.help}</DialogDescription>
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
        <DialogTitle className="text-[20px] font-extrabold tracking-[-0.3px]">Log out on all devices?</DialogTitle>
        <DialogDescription className="text-[14px] leading-[1.5] text-muted-ink">
          You will be logged out on every computer and phone, including this one. You will need your password to sign in again.
        </DialogDescription>
        <div className="flex gap-2.5">
          <Btn size="lg" disabled={busy} onClick={onClose}>Cancel</Btn>
          <Btn tone="primary" size="lg" className="flex-1" disabled={busy}
            onClick={async () => { setBusy(true); try { await onConfirm() } finally { setBusy(false) } }}>Log out on all devices</Btn>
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
        <DialogTitle className="text-[20px] font-extrabold tracking-[-0.3px]">Message {driver}</DialogTitle>
        <DialogDescription className="text-[13px] text-muted-ink">Shows up on the driver's phone page for {vehicle}.</DialogDescription>
        <form className="flex flex-col gap-3" onSubmit={async e => {
          e.preventDefault()
          if (!text.trim()) return
          setBusy(true)
          try { await onSend(text.trim()); setText('') } finally { setBusy(false) }
        }}>
          <textarea value={text} onChange={e => setText(e.target.value)} rows={3} maxLength={500} autoFocus
            placeholder="e.g. Use gate 4 at the Freeport, ramp 3 is closed."
            className="rounded-[14px] border border-line bg-chip p-3 text-[15px] text-ink outline-none focus-visible:border-amber" />
          <Btn tone="primary" size="lg" type="submit" disabled={busy || !text.trim()}>Send to {driver.split(' ')[0]}</Btn>
        </form>
      </DialogContent>
    </Dialog>
  )
}
