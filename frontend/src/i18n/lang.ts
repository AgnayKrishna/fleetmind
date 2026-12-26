// The languages, plural forms and number / date formats. No texts here; the driver page uses this file too.
export type Lang = 'lv' | 'ru' | 'en'
export const LANGS: Lang[] = ['lv', 'ru', 'en']
export const LOCALE: Record<Lang, string> = { en: 'en-GB', lv: 'lv-LV', ru: 'ru-RU' }
export const LANG_NAME: Record<Lang, string> = { lv: 'Latviešu', ru: 'Русский', en: 'English' }
export const isLang = (x: unknown): x is Lang => x === 'lv' || x === 'ru' || x === 'en'

/** The language on the screen now. Only index.ts changes it. */
export let lang: Lang = 'en'
export function changeLang(l: Lang) { lang = l }

// ---------- plurals: the number and the right word, "21 pasūtījums", "5 заказов" ----------
const RULES = { en: new Intl.PluralRules('en-GB'), lv: new Intl.PluralRules('lv-LV'), ru: new Intl.PluralRules('ru-RU') }

/** English: 1 order, 2 orders. */
export const en = (n: number, one: string, other: string) => `${n} ${RULES.en.select(n) === 'one' ? one : other}`
/** Latvian: 1 or 21 pasūtījums, 2 pasūtījumi, 0 or 10 to 20 pasūtījumu. */
export function lv(n: number, one: string, other: string, zero: string) {
  const r = RULES.lv.select(n)
  return `${n} ${r === 'one' ? one : r === 'zero' ? zero : other}`
}
/** Russian: 1 or 21 заказ, 2 to 4 заказа (also 1,5), 5 заказов. */
export function ru(n: number, one: string, few: string, many: string) {
  const r = RULES.ru.select(n)
  return `${n} ${r === 'one' ? one : r === 'many' ? many : few}`
}

// ---------- numbers and dates in the language on the screen ----------
export const num = (v: number, digits?: number) =>
  v.toLocaleString(LOCALE[lang], digits == null ? undefined : { minimumFractionDigits: digits, maximumFractionDigits: digits })
/** Money keeps its amount and currency; only the separators and the place of the sign follow the language. */
export const euro = (v: number, digits = 0) => v.toLocaleString(LOCALE[lang],
  { style: 'currency', currency: 'EUR', minimumFractionDigits: digits, maximumFractionDigits: digits })
// Always the companies' own time, whatever the computer is set to: the server's clock is Riga's too.
const timeZone = 'Europe/Riga'
const asDate = (d: string | number | Date) => (d instanceof Date ? d : new Date(typeof d === 'string' && d.length === 10 ? `${d}T12:00Z` : d))
const DAY = new Intl.DateTimeFormat('en-GB', { timeZone, day: '2-digit', month: '2-digit', year: 'numeric' })
const TIME = new Intl.DateTimeFormat('en-GB', { timeZone, hour: '2-digit', minute: '2-digit', hourCycle: 'h23' })
const SECONDS = new Intl.DateTimeFormat('en-GB', { timeZone, hour: '2-digit', minute: '2-digit', second: '2-digit', hourCycle: 'h23' })
/** 31.12.2026 in every language. A date without a time ("2026-12-31") is that day everywhere. how: another form, "December 2026". */
export const date = (d: string | number | Date, how?: Intl.DateTimeFormatOptions) =>
  how ? asDate(d).toLocaleDateString(LOCALE[lang], { timeZone, ...how }) : DAY.format(asDate(d)).replaceAll('/', '.')
/** 31.12.2026, 14:05 (seconds: 14:05:09) */
export const dateTime = (d: string | number | Date, seconds = false) => `${date(d)}, ${(seconds ? SECONDS : TIME).format(asDate(d))}`
/** How many days after a simulation's clock ("Day 3 14:00") a minute of it is. A live company's clock has the date itself: 0. */
export function daysAfter(clock: string, minute: number) {
  const day = /^Day (\d+)/.exec(clock)
  return day ? Math.max(0, Math.floor(minute / 1440) + 1 - Number(day[1])) : 0
}
