// How to add a text:
// 1. Put it in en/<area>.ts (an area is a screen). With a number or a name in it, it is a function: (n: number) => `${en(n, 'order', 'orders')} late`.
// 2. Add the same key to lv/<area>.ts and ru/<area>.ts. The type check fails until both have it. A new area: also one line in en/, lv/ and ru/index.ts.
// 3. Show it with t.<area>.<key>, read while rendering. A constant outside a function would stay in the first language.
// 4. A sentence the server sends (an error, a reason): add it to lv/server.ts and ru/server.ts and show it with tr(text).
// 5. Numbers, money and dates: num, euro, date and dateTime from here. tests/test_i18n.py finds English left in a .tsx file.
import { useSyncExternalStore } from 'react'
import { EN, type Texts } from './en/index.ts'
import { changeLang, isLang, lang, type Lang } from './lang.ts'
import { translator } from './match.ts'

export type { Texts }
export * from './lang.ts'

/** Every text in the language on the screen. English is in the bundle, the others are loaded when somebody needs them. */
export let t: Texts = EN
/** A sentence from the server in the language on the screen; one that isn't known stays in English. */
export let tr: (text: string) => string = text => text

const LOAD: Record<Exclude<Lang, 'en'>, () => Promise<{ texts: Texts; server: Record<string, string> }>> = {
  lv: () => import('./lv/index.ts'), ru: () => import('./ru/index.ts'),
}
const listeners = new Set<() => void>()
let wanted: Lang = 'en'
let phone = false

/** The driver page: it has its own texts in every language, so it never waits for the ones here, also without a connection. */
export function phonePage() { phone = true }

function show(l: Lang) {
  changeLang(l)
  document.documentElement.lang = l
  if (!phone) document.title = t.shell.pageTitle
  listeners.forEach(fn => fn())
}

/** Show this language. False if its texts couldn't be loaded (no connection): then nothing changes. */
export async function showLang(l: Lang): Promise<boolean> {
  wanted = l
  const load = async () => {
    const got = l === 'en' ? null : await LOAD[l]()
    if (wanted !== l) return                        // another one was chosen meanwhile
    t = got ? got.texts : EN
    tr = got ? translator(got.server) : text => text
    show(l)
  }
  if (phone) { show(l); load().catch(() => { /* messages from the server stay as they were */ }); return true }
  try { await load(); return true } catch { if (wanted === l) wanted = lang; return false }
}

/** Re-renders the component, and so everything in it, when the language changes. Once at the top of each page is enough. */
export function useLang(): Lang {
  useSyncExternalStore(subscribe, () => t)          // the texts can come a moment after the language
  return useSyncExternalStore(subscribe, () => lang)
}
const subscribe = (fn: () => void) => { listeners.add(fn); return () => { listeners.delete(fn) } }

const KEY = 'fmLang'
/** Before signing in, and for guests: the language chosen in this browser. A driver's phone starts in its own language. */
export function firstLang(): Lang {
  try { const l = localStorage.getItem(KEY); if (isLang(l)) return l } catch { /* storage blocked */ }
  const own = (navigator.language || '').slice(0, 2)
  return phone && (own === 'lv' || own === 'ru') ? own : 'en'
}
export function keepInBrowser(l: Lang) { try { localStorage.setItem(KEY, l) } catch { /* not kept */ } }

/** The text for a key the server sent (a status, a kind), if there is one. */
export const pick = <T,>(texts: Record<string, T>, key: string | null | undefined): T | undefined =>
  key != null && Object.hasOwn(texts, key) ? texts[key] : undefined
