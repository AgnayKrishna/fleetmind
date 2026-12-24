// Talks to the FastAPI backend. The dashboard and driver.html share one session token, so a
// sign-in carries over between them. The backend checks every role again.
import { firstLang, keepInBrowser, showLang, t, tr, type Lang } from '@/i18n'
import type { User } from './types'
import { backendUrl } from './backendUrl'

declare global {
  interface Window { FLEET_API_URL?: string }
}

const params = new URLSearchParams(location.search)
export const API = backendUrl(location.search, location.hostname, window.FLEET_API_URL)

function readStore(key: string) {
  try { return sessionStorage.getItem(key) || '' } catch { return '' }
}
function writeStore(key: string, value: string) {
  try { if (value) sessionStorage.setItem(key, value); else sessionStorage.removeItem(key) } catch { /* private mode */ }
}

let token = readStore('fmToken')
let demoKey = params.get('key') || readStore('fleetKey')
if (demoKey) writeStore('fleetKey', demoKey)

/** The message is already in the language on the screen; code that decides something looks at the status. */
export class ApiError extends Error {
  status: number
  constructor(status: number, message: string) {
    super(message)
    this.status = status
  }
}

type Listener = () => void
const loginListeners = new Set<Listener>()
/** Called when the session expires so the app can show the sign-in screen again. */
export function onLoginRequired(fn: Listener) {
  loginListeners.add(fn)
  return () => { loginListeners.delete(fn) }
}

export function authHeaders(): Record<string, string> {
  return token ? { Authorization: `Bearer ${token}` } : {}
}

export async function api<T>(path: string, body?: unknown): Promise<T> {
  const init: RequestInit = body === undefined
    ? { headers: authHeaders() }
    : { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Demo-Key': demoKey, ...authHeaders() },
        body: JSON.stringify(body) }
  const r = await fetch(API + path, init)
  const data = await r.json().catch(() => ({}))
  const err = (data as { error?: string }).error || ''
  if (r.status === 401) {
    if (err === 'login required') {
      setToken('')
      loginListeners.forEach(fn => fn())
    } else if (body !== undefined && err.includes('demo key')) {
      const k = window.prompt(t.common.demoKey)
      if (k) { demoKey = k.trim(); writeStore('fleetKey', demoKey); return api<T>(path, body) }
    }
  }
  // 503: the server is being updated and saved nothing. Like no connection: a waiting change stays in the queue.
  if (r.status === 503) throw new Error(err ? tr(err) : t.common.updating)
  if (!r.ok) throw new ApiError(r.status, err ? tr(err) : t.common.error(r.status))
  return data as T
}

// Signed out without a connection: the server's HttpOnly cookie still works, and this page can't delete it. So remember
// it, and sign out for real before anybody is let in with that cookie.
const OUT_KEY = 'fmSignedOut'
function signedOut(set?: boolean): boolean {
  try {
    if (set) localStorage.setItem(OUT_KEY, '1')
    else if (set === false) localStorage.removeItem(OUT_KEY)
    return !!localStorage.getItem(OUT_KEY)
  } catch { return false }
}

export function setToken(t: string) {
  if (t) signedOut(false)
  token = t
  writeStore('fmToken', t)
}

// ---------- language: one per user, saved on the account and shared with the Telegram bot ----------
let picked: Lang | null = null          // chosen on this page before signing in

/** The account's language wins. An account without one gets what was just chosen on the sign-in screen. */
async function signedIn(user: User): Promise<User> {
  if (user.lang) { await showLang(user.lang); picked = null }
  else if (picked && !user.must_change_password) {
    if (user.role !== 'guest') api('/api/auth/language', { lang: picked }).catch(() => { /* this browser remembers it */ })
    picked = null
  }
  return user
}

/** The LV / RU / EN switch. user = null on the sign-in screen: then only this browser remembers it, as for a guest. */
export async function setLanguage(l: Lang, user: User | null): Promise<'ok' | 'not loaded' | 'not saved'> {
  if (!await showLang(l)) return 'not loaded'
  keepInBrowser(l)
  if (!user || user.must_change_password) { picked = l; return 'ok' }
  if (user.role === 'guest') return 'ok'
  try { await api('/api/auth/language', { lang: l }); return 'ok' } catch { return 'not saved' }
}

/** The signed-in user (bearer token, or the HttpOnly cookie when the backend serves this page). */
export async function me(): Promise<User | null> {
  try {
    if (signedOut()) {
      await api('/api/auth/logout', {})
      signedOut(false)
    }
    const r = await fetch(API + '/api/auth/me', { headers: authHeaders() })
    return r.ok ? await signedIn((await r.json()).user) : null
  } catch { return null }
}

export async function login(username: string, password: string): Promise<User> {
  const d = await api<{ token: string; user: User }>('/api/auth/login', { username, password })
  setToken(d.token)
  return signedIn(d.user)
}

export async function loginGuest(): Promise<User> {
  const d = await api<{ token: string; user: User }>('/api/auth/guest', {})
  setToken(d.token)
  return signedIn(d.user)
}

/** Ends every other session; this device goes on with a fresh one. */
export async function changePassword(current: string, next: string): Promise<User> {
  const d = await api<{ token: string; user: User }>('/api/auth/password', { current_password: current, new_password: next })
  setToken(d.token)
  return signedIn(d.user)
}

export async function logout() {
  try { await api('/api/auth/logout', {}) } catch { signedOut(true) }
  setToken('')
  await showLang(firstLang())
}

/** Ends every session of this user, on all devices. Throws if the server didn't do it, so nobody thinks it worked. */
export async function logoutAll() {
  await api('/api/auth/logout-all', {})
  setToken('')
  await showLang(firstLang())
}

export const tileUrl = (layer: string) => `${API}/api/map/tile/${layer}/{z}/{x}/{y}.png`
