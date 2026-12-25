// Latvian: needs a native-speaker check
import type { reports as EN } from '../en/reports.ts'

export const reports: typeof EN = {
  tile: {
    delivered: 'piegādāti', onTime: 'laikā', km: 'nobraukti km', fuel: 'degviela un uzlāde', saved: 'ietaupīts lētākās stacijās', perKm: 'enerģijas izmaksas par km',
    revenue: vat => `ieņēmumi, ${vat}`, profit: vat => `peļņa, ${vat}`, co2: 'kg CO₂', decisions: 'MI lēmumi / apstiprinājuši cilvēki',
  },
  history: 'Vēsture', kept: 'Saglabājas pēc pārstartēšanas', what: { orders: 'Pasūtījumi', approvals: 'Apstiprinājumi', decisions: 'MI lēmumi' },
  cantLoad: why => `Neizdevās ielādēt vēsturi: ${why}`, empty: 'Vēl nekas nav saglabāts.',
  col: {
    order: 'Pasūtījums', route: 'Maršruts', load: 'Krava', status: 'Statuss', vehicle: 'Auto', late: 'Kavējas', id: 'Nr.', decision: 'Lēmums', state: 'Stāvoklis',
    by: 'Izlēma', when: 'Kad', who: 'Kas', what: 'Ko',
  },
  state: { pending: 'gaida', approved: 'apstiprināts', rejected: 'noraidīts', expired: 'beidzies termiņš' },
  savings: 'Ietaupījumu pārskats', cantLoadSavings: why => `Neizdevās ielādēt ietaupījumu pārskatu: ${why}`,
  week: 'Nedēļa', weekOf: (label, week) => `nedēļa ${label} (${week})`, thisWeek: label => `Šī nedēļa (${label})`,
  exportCsv: 'Eksportēt CSV', print: 'Drukāt', how: 'Kā tas aprēķināts',
  kind: 'Lēmuma veids', auto: 'Izlemts automātiski', minutesEach: 'Minūtes katram ar roku', minutesSaved: 'Ietaupītās minūtes',
  past: 'Iepriekšējo nedēļu pārskati', fuelSaved: 'Ietaupīts uz degvielas', lateAvoided: 'Novērsti kavējumi', autoDecisions: 'Automātiski lēmumi', planningTime: 'Plānošanas laiks',
  actions: 'Darbības', open: 'Atvērt', openFor: label => `Atvērt pārskatu: ${label}`, csvFor: label => `Lejupielādēt CSV: ${label}`,
}
