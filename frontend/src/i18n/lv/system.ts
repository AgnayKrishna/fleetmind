// Latvian: needs a native-speaker check
import type { system as EN } from '../en/system.ts'
import { lv } from '../lang.ts'

export const system: typeof EN = {
  title: 'Sistēmas stāvoklis', refresh: 'Atjaunot', cantLoad: why => `Neizdevās ielādēt sistēmas stāvokli: ${why}`,
  updated: at => `Atjaunots ${at}`, never: 'nekad', unknown: 'Pašlaik nav zināms', off: 'Izslēgts', on: 'Ieslēgts', none: 'Nav',
  ofMost: (used, most) => `${used} no ${most}`,
  database: 'Datubāze', answers: ms => `Atbild, ${ms} ms`, noAnswer: 'Neatbild',
  schema: (version, newest) => `Shēmas versija: ${version}, jaunākā: ${newest}`,
  photos: 'Foto krātuve', bucket: 'Privāta krātuve', disk: 'Šī servera disks', notSetUp: 'Nepareizi iestatīts', diskHint: 'Nomainot serveri, foto var pazust.',
  backup: 'Rezerves kopija', lastBackup: at => `Pēdējā derīgā kopija: ${at}`, lastFailure: (at, why) => `Pēdējā neveiksme: ${at}, ${why}`,
  rows: (_, shown) => `rindas: ${shown}`, backupOff: 'Ikdienas rezerves kopija ir izslēgta',
  server: 'Serveris', uptime: time => `Darbojas ${time}`, memory: used => `Atmiņa: ${used}`, d: 'd.',
  services: 'Ārējie pakalpojumi', servicesHint: 'Pēc pēdējiem īstajiem pieprasījumiem kopš palaišanas. Šīs lapas atvēršana tiem neko nejautā.',
  service: 'Pakalpojums', state: 'Stāvoklis', today: 'Pieprasījumi šodien', lastOk: 'Pēdējoreiz izdevās', lastError: 'Pēdējā kļūda',
  companies: 'Uzņēmumi', company: 'Uzņēmums', trackers: 'GPS ierīces', telegram: 'Telegram', lastSeen: at => `pēdējais signāls: ${at}`,
  sample: 'parauga autoparks', noTrackers: 'Nav pieslēgts', teltonika: n => `Teltonika, ${lv(n, 'ierīce', 'ierīces', 'ierīču')}`,
  errors: 'Kļūdas kopš palaišanas', noErrors: 'Kļūdu nav.', time: 'Laiks', what: 'Kas', where: 'Kur', request: 'Pieprasījuma numurs', other: 'Cita',
  serviceNames: {
    tomtom: 'TomTom maršruti', tomtom_tiles: 'TomTom karte', here: 'HERE maršruti', osrm: 'OSRM maršruti', weather: 'Laikapstākļi', claude: 'Claude', telegram: 'Telegram',
  },
  states: {
    on: 'Ieslēgts', off: 'Izslēgts', paused: 'Apturēts', 'limit reached': 'Limits sasniegts', running: 'Darbojas', stopped: 'Nedarbojas', replaced: 'Tiek atjaunināts',
  },
  mine: {
    title: 'Sistēma', label: 'Jūsu uzņēmuma sistēmas stāvoklis', on: 'ieslēgts', off: 'izslēgts', backup: 'Pēdējā rezerves kopija', noBackup: 'vēl nav',
    unknown: 'pašlaik nav zināms', notConnected: 'nav pieslēgtas', seenNever: 'pieslēgtas, signāla vēl nav bijis', sample: 'parauga autoparkam netiek lietotas',
  },
}
