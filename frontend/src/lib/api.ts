// Talks to the FastAPI backend. The dashboard and driver.html share one session token, so a
// sign-in carries over between them. The backend checks every role again.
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
  if (r.status === 401) {
    const err = (data as { error?: string }).error || ''
    if (err === 'login required') {
      setToken('')
      loginListeners.forEach(fn => fn())
    } else if (body !== undefined && err.includes('demo key')) {
      const k = window.prompt('This demo is locked for changes. Demo password:')
      if (k) { demoKey = k.trim(); writeStore('fleetKey', demoKey); return api<T>(path, body) }
    }
  }
  // 503: the server is being updated and saved nothing. Like no connection: a waiting change stays in the queue.
  if (r.status === 503) throw new Error((data as { error?: string }).error || 'The server is being updated')
  if (!r.ok) throw new ApiError(r.status, (data as { error?: string }).error || `Error ${r.status}`)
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

/** The signed-in user (bearer token, or the HttpOnly cookie when the backend serves this page). */
export async function me(): Promise<User | null> {
  try {
    if (signedOut()) {
      await api('/api/auth/logout', {})
      signedOut(false)
    }
    const r = await fetch(API + '/api/auth/me', { headers: authHeaders() })
    return r.ok ? (await r.json()).user : null
  } catch { return null }
}

export async function login(username: string, password: string): Promise<User> {
  const d = await api<{ token: string; user: User }>('/api/auth/login', { username, password })
  setToken(d.token)
  return d.user
}

export async function loginGuest(): Promise<User> {
  const d = await api<{ token: string; user: User }>('/api/auth/guest', {})
  setToken(d.token)
  return d.user
}

/** Ends every other session; this device goes on with a fresh one. */
export async function changePassword(current: string, next: string): Promise<User> {
  const d = await api<{ token: string; user: User }>('/api/auth/password', { current_password: current, new_password: next })
  setToken(d.token)
  return d.user
}

export async function logout() {
  try { await api('/api/auth/logout', {}) } catch { signedOut(true) }
  setToken('')
}

/** Ends every session of this user, on all devices. Throws if the server didn't do it, so nobody thinks it worked. */
export async function logoutAll() {
  await api('/api/auth/logout-all', {})
  setToken('')
}

export const tileUrl = (layer: string) => `${API}/api/map/tile/${layer}/{z}/{x}/{y}.png`
