// How the server is doing: the staff's status page, and the "System" line in a company's settings.
import { en } from '../lang.ts'

export const system = {
  title: 'System status', refresh: 'Refresh', cantLoad: (why: string) => `Couldn't load the system status: ${why}`,
  updated: (at: string) => `Updated ${at}`, never: 'never', unknown: 'Not known now', off: 'Off', on: 'On', none: 'None',
  ofMost: (used: string, most: string) => `${used} of ${most}`,
  database: 'Database', answers: (ms: string) => `Answers, ${ms} ms`, noAnswer: "Doesn't answer",
  schema: (version: string, newest: string) => `Schema version ${version}, newest ${newest}`,
  photos: 'Photo storage', bucket: 'Private bucket', disk: "This server's disk", notSetUp: 'Set up wrong', diskHint: 'Photos can be lost when the server is replaced.',
  backup: 'Backup', lastBackup: (at: string) => `Last good backup: ${at}`, lastFailure: (at: string, why: string) => `Last failure: ${at}, ${why}`,
  rows: (n: number, shown: string) => `${shown} ${n === 1 ? 'row' : 'rows'}`, backupOff: 'The daily backup is off',
  server: 'Server', uptime: (time: string) => `Running for ${time}`, memory: (used: string) => `Memory: ${used}`, d: 'd',
  services: 'Outside services', servicesHint: 'From the last real requests since the start. Opening this page asks them nothing.',
  service: 'Service', state: 'State', today: 'Requests today', lastOk: 'Last success', lastError: 'Last error',
  companies: 'Companies', company: 'Company', trackers: 'GPS trackers', telegram: 'Telegram', lastSeen: (at: string) => `last seen ${at}`,
  sample: 'sample fleet', noTrackers: 'Not connected', teltonika: (n: number) => `Teltonika, ${en(n, 'device', 'devices')}`,
  errors: 'Errors since the start', noErrors: 'No errors.', time: 'Time', what: 'What', where: 'Where', request: 'Request number', other: 'Other',
  serviceNames: { tomtom: 'TomTom routes', tomtom_tiles: 'TomTom map', here: 'HERE routes', osrm: 'OSRM routes', weather: 'Weather', claude: 'Claude', telegram: 'Telegram' },
  states: { on: 'On', off: 'Off', paused: 'Paused', 'limit reached': 'Limit reached', running: 'Running', stopped: 'Stopped', replaced: 'Being updated' },
  mine: {
    title: 'System', label: 'System status of your company', on: 'on', off: 'off', backup: 'Last backup', noBackup: 'none yet', unknown: 'not known now',
    notConnected: 'not connected', seenNever: 'connected, nothing received yet', sample: 'not used by a sample fleet',
  },
}
