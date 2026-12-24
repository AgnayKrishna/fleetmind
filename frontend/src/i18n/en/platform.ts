// FleetMind staff: the platform overview and the companies on this server.
import { en } from '../lang.ts'

const calls = (n: number) => en(n, 'call', 'calls')

export const platform = {
  health: { ok: 'Healthy', watch: 'Watch', act: 'Act now', trial: 'Trial' },
  plan: { Full: 'Full', 'On Mapon': 'On Mapon', Trial: 'Trial', Founding: 'Founding', Demo: 'Demo' }, phoneApp: 'Phone app',
  noKey: 'No key set', ready: 'Ready, no routes yet', standby: 'Standby', okFailed: (ok: number, failed: number) => `${ok} ok, ${failed} failed`,
  totals: 'Platform totals',
  tile: {
    companies: 'Companies', vehicles: 'Vehicles connected', revenue: 'Monthly revenue', aiCost: 'AI cost since start', decisions: 'AI decisions today', uptime: 'Uptime, 30 days',
  },
  plusSamples: (n: number) => `plus ${en(n, 'sample row', 'sample rows')} below`, brokenNow: (n: number) => `${n} broken down now`, silent: (n: number) => `${n} without a signal`,
  reporting: 'all reporting', simulated: 'simulated', vsLastMonth: (sum: string) => `${sum} vs last month`,
  apiCalls: (n: number) => `${n} Claude API ${n === 1 ? 'call' : 'calls'}`, rulesFree: 'rules mode, no API cost', claudeCode: 'Claude Code mode',
  undone: (n: number) => `${n} undone by users`, incidents: (n: number) => en(n, 'incident', 'incidents'),
  integrations: 'Integrations',
  service: { tomtom: 'TomTom routing', here: 'HERE (backup)', osrm: 'OSRM (basic roads)', weather: 'Open-Meteo weather', claude: 'Claude', telegram: 'Telegram bot' },
  weatherDefault: 'Not answering, using a default', weatherOk: (text: string) => `OK, ${text}`, claudeOff: 'Off, rules engine only',
  claudeErrors: (n: number) => `Errors: ${n}`, claudeOk: (n: number) => `OK, ${calls(n)}`, notConnected: 'Not connected yet',
  attention: 'Needs your attention',
  aiDown: (company: string) => `${company}: the AI team isn’t answering`, rulesRun: (why: string) => `${why}. Rules keep running.`,
  basicRoutes: (n: number) => `${en(n, 'route is a straight-line estimate', 'routes are straight-line estimates')}`, basicRoutesHelp: 'No routing service answered for them. Drivers should check bridge heights.',
  waiting: (n: number, company: string) => `${en(n, 'decision', 'decisions')} waiting at ${company}`, waitingHelp: (admin: string) => `For ${admin} or their dispatchers. You can look but not decide.`,
  undoRate: (company: string, pct: number) => `${company} undo rate is ${pct}%`, undoRateHelp: 'Usual is under 6%. Their dispatcher may want different limits.',
  trialEnds: (company: string, days: number) => `${company} trial ends in ${en(days, 'day', 'days')}`, trialHelp: (decisions: number, undone: number) => `${decisions} decisions a day, ${undone} undone. Good moment to call them.`,
  customers: 'Customer companies', companies: 'Companies', filter: 'Filter companies', filters: { all: 'All', ok: 'Healthy', watch: 'Needs a look', trial: 'Trials' },
  col: {
    company: 'Company', plan: 'Plan', vehicles: 'Vehicles', monthly: 'Monthly', tracker: 'Tracker data', decisions: 'AI decisions today', cost: 'AI cost', health: 'Health',
  },
  users: (n: number) => en(n, 'user', 'users'), usersLoading: '… users',
  settingsOf: (company: string) => `${company} settings (read only, for support):`, limit: (sum: string) => `dispatcher approval limit ${sum}`,
  looksAfter: (name: string, trucks: number) => `${name} looks after ${en(trucks, 'truck', 'trucks')}`,

  // ---------- companies ----------
  onServer: 'Companies on this server', newCompany: 'New company', cantLoad: (why: string) => `Couldn't load the companies: ${why}`,
  sampleFleet: 'Sample fleet', notActive: 'Not active', viewing: 'You are viewing this one', adminOf: (username: string) => `${username}, company admin`,
  resetPassword: 'Reset password', resetOf: (name: string) => `Reset the password of ${name}`, firstAdmin: 'Create the first admin', view: 'View', viewOf: (name: string) => `View ${name}`,
  newHelp: 'It starts with no users. Next you create its first admin.', create: 'Create company', companyName: 'Company name', fleet: 'Fleet',
  ownVehicles: 'Its own vehicles (starts empty)', trySample: 'Sample fleet, to try things out',
  firstAdminOf: (company: string) => `First admin of ${company}`, createAdmin: 'Create admin', firstAdminHelp: 'This person adds everyone else. You get a temporary password to give them.',
  name: 'Name', username: 'Username', usernameHelp: 'Letters a-z, numbers, dot, dash, or their e-mail address.',
  askReset: (name: string) => `Reset the password of ${name}?`,
  resetHelp: (company: string) => `Only for an admin of ${company} who is locked out. Their old password stops working and they are signed out everywhere.`,
}
