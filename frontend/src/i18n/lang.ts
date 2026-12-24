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
const asDate = (d: string | number | Date) => (d instanceof Date ? d : new Date(typeof d === 'string' && d.length === 10 ? `${d}T12:00` : d))
/** 31/12/2026, 31.12.2026. A date without a time ("2026-12-31") is that day everywhere. */
export const date = (d: string | number | Date, how?: Intl.DateTimeFormatOptions) =>
  asDate(d).toLocaleDateString(LOCALE[lang], how ?? { day: '2-digit', month: '2-digit', year: 'numeric' })
export const dateTime = (d: string | number | Date) =>
  asDate(d).toLocaleString(LOCALE[lang], { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' })
