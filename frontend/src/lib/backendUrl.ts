// Which server this page talks to. No imports, so tests/test_web_security.py can run it in Node.

const local = (host: string) => ['localhost', '127.0.0.1', '[::1]'].includes(host)

/** ?api=http://localhost:8000 only works on a developer's own PC. Anywhere else a link with ?api=https://... could send
 *  the password someone types here, or their session, to a stranger's server. Set the address in docs/config.js. */
export function backendUrl(search: string, hostname: string, configured?: string): string {
  const asked = new URLSearchParams(search).get('api')
  if (asked && local(hostname)) {
    try {
      const u = new URL(asked)
      if (local(u.hostname) && /^https?:$/.test(u.protocol)) return u.origin
    } catch { /* not an address */ }
  }
  return (configured || '').replace(/\/$/, '')
}
