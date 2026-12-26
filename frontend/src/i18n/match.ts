// Sentences that come from the server in English, put into another language. A key is the English sentence with its
// changing parts as {name}; the translation has the same parts. {name:t} is itself a sentence from this list, {name:n} is
// only digits, {name:w} one word. Keys that start with a small letter also fit the same text with a capital one.
export type ServerTexts = Record<string, string>

/** The server's own sentences are far shorter. Trying every rule on a very long text would hold up the page. */
const LONGEST = 4000
const PART = /\{(\w+)(?::([tnw]))?\}/g
const escape = (s: string) => s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')

interface Rule { re: RegExp; names: { name: string; kind?: string }[]; to: string; open: boolean; size: number }
/** What a sentence starts with (a name, a number) can't reach back into the text before it ("J. Ozols" is fine). */
const FIRST = '((?:(?!(?<=(?:\\w\\w|\\))[.!?]|[:;]) )[^])+?)'

/** A function that translates one text: the whole of it, else sentence by sentence. What isn't in the list stays as it is. */
export function translator(texts: ServerTexts) {
  const exact = new Map<string, string>(), rules: Rule[] = []
  for (const [from, to] of Object.entries(texts)) {
    const names = [...from.matchAll(PART)].map(m => ({ name: m[1], kind: m[2] }))
    if (!names.length) { exact.set(from, to); continue }
    const fixed = from.split(/\{\w+(?::[tnw])?\}/).map(escape)
    const part = (i: number) => names[i].kind === 'n' ? '(\\d+)' : names[i].kind === 'w' ? '(\\S+)' : i === 0 && !fixed[0] ? FIRST : '([^]+?)'
    rules.push({ re: new RegExp(`^${fixed.map((x, i) => x + (i < names.length ? part(i) : '')).join('')}$`), names, to, open: !fixed[0], size: fixed.join('').length })
  }
  rules.sort((a, b) => Number(a.open) - Number(b.open) || b.size - a.size)          // the most exact sentence first
  const cache = new Map<string, string>()

  function whole(text: string): string | null {
    const hit = exact.get(text)
    if (hit !== undefined) return hit
    for (const r of rules) {
      const m = r.re.exec(text)
      if (!m) continue
      const found = Object.fromEntries(r.names.map((n, i) => [n.name, n.kind === 't' ? tr(m[i + 1]) : m[i + 1]]))
      return r.to.replace(PART, (_, name: string) => found[name])
    }
    return null
  }
  /** Also when only the full stop or the first letter's case differs ("overdue by 5 km" / "Overdue by 5 km."). */
  function loose(text: string): string | null {
    const hit = whole(text)
    if (hit !== null) return hit
    const dot = text.endsWith('.') ? '.' : '', bare = dot ? text.slice(0, -1) : text
    const low = bare.charAt(0).toLowerCase() + bare.slice(1)
    if (dot) { const x = whole(bare); if (x !== null) return x + dot }
    if (low !== bare) { const x = whole(low); if (x !== null) return x.charAt(0).toUpperCase() + x.slice(1) + dot }
    return null
  }
  /** One sentence; else what is before and after its first ": " or "; " ("LV-T01: overdue by 5 km; 3 days left"). */
  function sentence(s: string): string {
    const hit = loose(s)
    if (hit !== null) return hit
    const m = /[:;] /.exec(s)
    return m ? sentence(s.slice(0, m.index)) + m[0] + sentence(s.slice(m.index + 2)) : s
  }
  function tr(text: string): string {
    if (!text || text.length > LONGEST) return text
    const known = cache.get(text)
    if (known !== undefined) return known
    const out = loose(text) ?? text.split(/(?<=[.!?]) (?=\S)/).map(sentence).join(' ')
    if (cache.size > 3000) cache.clear()
    cache.set(text, out)
    return out
  }
  return tr
}
