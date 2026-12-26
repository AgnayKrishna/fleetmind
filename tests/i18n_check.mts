// Run by test_i18n.py in Node: node --experimental-strip-types i18n_check.mts <frontend folder>. Prints JSON:
// left = English words written straight into a .tsx file, keys = the keys of every language, said = sentences through tr().
import { readdirSync, readFileSync } from 'node:fs'
import { join, relative } from 'node:path'
import { pathToFileURL } from 'node:url'

const FRONTEND = process.argv[2], SRC = join(FRONTEND, 'src')
const { parseSync } = await import(pathToFileURL(join(FRONTEND, 'node_modules/vite/dist/node/index.js')).href)

// ---------- 1. English left in the screens ----------
// Names, file or number formats and the licence category CE: the same in every language.
const SAME = /\b(FleetMind|Telegram|Claude|Mapon|Teltonika|Gmail|TomTom|HERE|OSRM|OpenStreetMap|OpenFreeMap|MapLibre|MapTiler|CSV|PDF|Excel|AdBlue|Navirec|LV|RU|EN|EU|CO2|API|UTC|IMEI|GPS|HTML|Ctrl|km|kg|kB|kWh|kW|EUR|L|CE|Noto Sans Bold|start(?<=\/start))\b|var\([^)]*\)/g
// The made-up customers on the platform overview: company names, marked there as sample data.
const SAMPLES = ['Kurzeme Logistika', 'Daugava Trans', 'Vidzeme Piegade', 'Riga Fresh Vans', 'Ogre Buvmateriali']
const SHOWN = new Set(['aria-label', 'aria-description', 'aria-roledescription', 'aria-valuetext', 'title', 'placeholder', 'alt', 'label', 'help',
  'hint', 'submit', 'confirm', 'note', 'text', 'description', 'heading', 'message', 'body', 'detail', 'empty'])
const words = (s: string) => !SAMPLES.includes(s) && /[A-Za-z]{2,}/.test(s.replace(SAME, ''))
const sentence = (s: string) => /^[A-Z][a-z’']+ [A-Za-z]|[a-z] [a-z’']+ [a-z]+[.?!]$/.test(s.trim()) && words(s)

export function leftInScreen(file: string, code: string): string[] {
  const { program, errors } = parseSync(file, code), out: string[] = []
  if (errors.length) throw new Error(`${file}: ${errors[0].message}`)
  const flag = (n: any, s: string) => out.push(`${file}:${code.slice(0, n.start).split('\n').length}: ${s.trim().slice(0, 80)}`)
  const pieces = (n: any): string | null => n.type === 'Literal' && typeof n.value === 'string' ? n.value
    : n.type === 'TemplateLiteral' ? n.quasis.map((q: any) => q.value.cooked).join(' ') : null
  const name = (n: any): string => n.type === 'MemberExpression' ? `${name(n.object)}.${name(n.property)}` : n.name ?? String(n.value ?? '')

  /** A value somebody sees: every text in it counts, also behind ? : && || and +. */
  function shown(n: any) {
    if (!n) return
    const s = pieces(n)
    if (s !== null) { if (words(s)) flag(n, s); n.expressions?.forEach(shown) }
    else if (n.type === 'ConditionalExpression') { shown(n.consequent); shown(n.alternate) }
    else if (n.type === 'LogicalExpression') { if (n.operator !== '&&') shown(n.left); shown(n.right) }
    else if (n.type === 'BinaryExpression') { if (n.operator === '+') { shown(n.left); shown(n.right) } }
    else if (/^(TSAs|TSNonNull|TSSatisfies|Parenthesized)Expression$|^JSXExpressionContainer$/.test(n.type)) shown(n.expression)
    else if (n.type === 'ArrayExpression') n.elements.forEach(shown)
  }
  function visit(n: any) {
    if (Array.isArray(n)) return n.forEach(visit)
    if (!n || typeof n.type !== 'string' || n.type === 'ImportDeclaration' || (n.type.startsWith('TS') && !n.type.endsWith('Expression'))) return
    if (n.type === 'JSXText') { if (words(n.value.replace(/&\w+;/g, ' '))) flag(n, n.value) }
    else if (n.type === 'JSXElement' || n.type === 'JSXFragment') n.children.filter((c: any) => c.type === 'JSXExpressionContainer').forEach(shown)
    else if (n.type === 'JSXAttribute' && SHOWN.has(name(n.name))) shown(n.value)
    else if (n.type === 'Property' && SHOWN.has(name(n.key))) shown(n.value)
    else if (n.type === 'CallExpression' && /^(toast(\.\w+)?|setErr|setError|window\.(alert|confirm|prompt)|alert|confirm|prompt)$/.test(name(n.callee))) shown(n.arguments[0])
    else if (n.type === 'NewExpression' && name(n.callee) === 'Error') shown(n.arguments[0])
    else if (n.type === 'BinaryExpression' && /^[!=]==?$/.test(n.operator)) return                // compared with an id, not shown
    else { const s = pieces(n); if (s !== null && sentence(s)) flag(n, s) }                     // a sentence in a constant, a list, a call
    Object.values(n).forEach(v => { if (v && typeof v === 'object') visit(v) })
  }
  visit(program.body)
  return [...new Set(out)]
}

const screens = (readdirSync(SRC, { recursive: true }) as string[]).filter(f => f.endsWith('.tsx')).map(f => join(SRC, f))
const left = screens.flatMap(f => leftInScreen(relative(SRC, f).replaceAll('\\', '/'), readFileSync(f, 'utf8')))

// ---------- 2. the same keys in every language ----------
const load = (f: string) => import(pathToFileURL(join(SRC, 'i18n', f)).href)
const { EN } = await load('en/index.ts'), lv = await load('lv/index.ts'), ru = await load('ru/index.ts')
const flat = (o: any, at = ''): string[] => Object.entries(o).flatMap(([k, v]) => {
  const key = at ? `${at} > ${k}` : k
  return typeof v === 'object' && v ? flat(v, key) : [`${key} (${typeof v === 'function' ? 'function' : 'text'})`]
})
const empty = (o: any, at = ''): string[] => Object.entries(o).flatMap(([k, v]) =>
  typeof v === 'object' && v ? empty(v, `${at}${k} > `) : v === '' ? [at + k] : [])

// ---------- 3. sentences from the server, plurals ----------
const { translator } = await load('match.ts')
const lang = await load('lang.ts')
const input = JSON.parse(readFileSync(0, 'utf8') || '{}')
const tr = { lv: translator(lv.server), ru: translator(ru.server) }
console.log(JSON.stringify({
  screens: screens.length, left,
  caught: leftInScreen('example.tsx', input.example ?? ''),
  keys: { en: flat(EN), lv: flat(lv.texts), ru: flat(ru.texts) }, empty: { lv: empty(lv.texts), ru: empty(ru.texts) },
  server: { lv: lv.server, ru: ru.server },
  said: { lv: (input.say ?? []).map(tr.lv), ru: (input.say ?? []).map(tr.ru) },
  plurals: { lv: [0, 1, 2, 11, 21].map(n => lv.texts.common.orders(n)), ru: [0, 1, 2, 5, 11, 21, 22].map(n => ru.texts.common.orders(n)) },
  dates: ['lv', 'ru', 'en'].map(l => { lang.changeLang(l); return [lang.date('2026-12-31'), lang.euro(1234.5, 2)] }),
  times: ['lv', 'ru', 'en'].map(l => { lang.changeLang(l); return [lang.date('2026-12-31'), lang.dateTime('2026-12-31T23:30:00+00:00'), lang.dateTime('2026-06-24T21:05:00Z'), lang.dateTime(1798759809000, true)] }),
  later: [['Day 1 06:20', 2 * 1440 + 840], ['Day 3 06:20', 2 * 1440 + 840], ['Day 3 06:20', 60], ['26 Dec 14:05', 1440 * 1020820]].map(([clock, at]) => lang.daysAfter(clock, at)),
}))
