// Connect Telegram (driver page): a one-time code for the driver's own account, or disconnect. GET/POST /api/driver/telegram...
import { useCallback, useEffect, useRef, useState } from 'react'
import { toast } from 'sonner'
import { api, ApiError } from '@/lib/api'
import type { Lang } from '@/i18n'
import type { STRINGS } from './i18n'

interface Status { enabled: boolean; linked: boolean; code_open: boolean }
interface Code { code: string; valid_min: number; link: string | null }

const main = 'flex min-h-[50px] flex-1 items-center justify-center rounded-[14px] bg-ink px-2 font-extrabold text-[var(--fm-solid)] disabled:opacity-50'
const other = 'min-h-[50px] flex-1 rounded-[14px] border border-line px-2 font-bold disabled:opacity-50'

export function TelegramCard({ t, lang, onClose }: { t: typeof STRINGS.en; lang: Lang; onClose: () => void }) {
  const [s, setS] = useState<Status | null>(null)
  const [code, setCode] = useState<Code | null>(null)
  const [busy, setBusy] = useState(false)

  const changes = useRef(0)                  // an answer that was asked for before a change is old
  const load = useCallback(() => {
    const asked = changes.current
    return api<Status>('/api/driver/telegram').then(x => {
      if (asked !== changes.current) return
      setS(x)
      if (!x.code_open) setCode(null)        // used, or too old
    }).catch(() => { /* no signal: asked again */ })
  }, [])
  useEffect(() => {
    load()
    const timer = window.setInterval(load, 4000)
    return () => window.clearInterval(timer)
  }, [load])

  async function run(what: () => Promise<void>) {
    setBusy(true)
    try { await what() } catch (e) { toast.error(e instanceof ApiError ? e.message : t.tg.failed) } finally { changes.current++; setBusy(false) }
  }
  const getCode = () => run(async () => {
    const c = await api<Code>('/api/driver/telegram/code', { lang })
    setCode(c)
    setS(x => x && { ...x, code_open: true })
  })
  const disconnect = () => run(async () => {
    setS(await api<Status>('/api/driver/telegram/disconnect', {}))
    setCode(null)
  })

  return (
    <section aria-label="Telegram" className="mx-4 mb-6 flex flex-col gap-2 rounded-[16px] bg-[var(--fm-solid)] p-3">
      <h3 className="text-[15px] font-extrabold">Telegram</h3>
      <p role="status" className="text-[14px]">
        {!s ? '…' : code ? t.tg.send.replace('{n}', String(code.valid_min)) : s.linked ? t.tg.connected : s.enabled ? t.tg.help : t.tg.off}
      </p>
      {code && <p className="rounded-[12px] bg-chip p-3 text-center font-mono text-[22px] font-bold select-all">/start {code.code}</p>}
      <div className="flex gap-2">
        <button onClick={onClose} className={other}>{t.back}</button>
        {code?.link ? <a href={code.link} target="_blank" rel="noreferrer" className={main}>{t.tg.open}</a>
          : s?.linked && !code ? <button onClick={disconnect} disabled={busy} className={main}>{t.tg.disconnect}</button>
          : s?.enabled && !code && <button onClick={getCode} disabled={busy} className={main}>{t.tg.get}</button>}
      </div>
    </section>
  )
}
