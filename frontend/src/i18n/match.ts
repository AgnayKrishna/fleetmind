// Sentences that come from the server in English, put into another language. A key is the English sentence with its
// changing parts as {name}; the translation has the same parts. {name:t} is itself a sentence from this list.
export type ServerTexts = Record<string, string>

const PART = /\{(\w+)(:t)?\}/g
const escape = (s: string) => s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')

interface Rule { re: RegExp; names: { name: string; again: boolean }[]; to: string }

/** A function that translates one text: the whole of it, else sentence by sentence. What isn't in the list stays as it is. */
export function translator(texts: ServerTexts) {
  const exact = new Map<string, string>(), rules: Rule[] = []
  for (const [from, to] of Object.entries(texts)) {
    const names = [...from.matchAll(PART)].map(m => ({ name: m[1], again: !!m[2] }))
    if (!names.length) { exact.set(from, to); continue }
    rules.push({ re: new RegExp(`^${from.split(/\{\w+(?::t)?\}/).map(escape).join('([^]+?)')}$`), names, to })
  }
  rules.sort((a, b) => b.re.source.length - a.re.source.length)          // the most exact sentence first
  const cache = new Map<string, string>()

  function whole(text: string): string | null {
    const hit = exact.get(text)
    if (hit !== undefined) return hit
    for (const r of rules) {
      const m = r.re.exec(text)
      if (!m) continue
      const found = Object.fromEntries(r.names.map((n, i) => [n.name, n.again ? tr(m[i + 1]) : m[i + 1]]))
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
  function tr(text: string): string {
    if (!text) return text
    const known = cache.get(text)
    if (known !== undefined) return known
    const out = loose(text) ?? text.split(/(?<=[.!?]) (?=\S)/).map(s => loose(s) ?? s).join(' ')
    if (cache.size > 3000) cache.clear()
    cache.set(text, out)
    return out
  }
  return tr
}
