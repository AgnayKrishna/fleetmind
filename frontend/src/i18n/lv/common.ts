// Latvian: needs a native-speaker check
import type { common as EN } from '../en/common.ts'
import { lv } from '../lang.ts'

export const common: typeof EN = {
  close: 'Aizvērt', cancel: 'Atcelt', send: 'Sūtīt', done: 'Gatavs', save: 'Saglabāt', copied: 'Nokopēts', loading: 'Ielādē…',
  tryAgain: 'Mēģināt vēlreiz', show: 'Rādīt', saving: 'Saglabā…', undo: 'Atsaukt', back: 'Atpakaļ', choose: 'Izvēlieties…', all: 'Visi', none: 'nav',
  remove: 'Noņemt', edit: 'Labot', yes: 'jā', no: 'nē', retry: 'Vēlreiz',
  language: 'Valoda',
  sampleData: 'Parauga dati', sampleTitle: 'Izdomātas stacijas un cenas, kamēr nav pieslēgti īstie dati',
  you: 'Jūs', people: 'Cilvēki', exclVat: 'bez PVN',
  h: 'h', min: 'min', km: 'km', kg: 'kg',
  noConnection: 'Nav savienojuma. Mēģiniet vēlreiz.', cantReach: 'Nevar sasniegt serveri.',
  updating: 'Serveris tiek atjaunināts', error: status => `Kļūda ${status}`,
  demoKey: 'Šajā demonstrācijā izmaiņas ir slēgtas. Demonstrācijas parole:',

  status: { route: 'Ceļā', loading: 'Iekraujas', parked: 'Stāv', risk: 'Var nokavēt', act: 'Rīkojieties', nosignal: 'Nav signāla' },
  noPosition: 'Vēl nav pozīcijas', noSignalSince: at => `Nav signāla kopš ${at}`,
  liveGps: 'GPS tiešraidē', simulation: 'Simulācija',
  doing: {
    to_pickup: 'Brauc uz iekraušanu', to_dropoff: 'Piegādā', to_depot: 'Brauc uz bāzi', to_fuel: 'Brauc uzpildīties vai uzlādēties',
    routing: 'Plāno maršrutu', loading: 'Iekraujas', unloading: 'Izkraujas', idle: 'Brīvs', break: 'Vadītāja pārtraukums',
    refuel: 'Uzpildās vai uzlādējas', broken: 'Salūzis', service: 'Servisā',
  },
  nightRest: 'Nakts atpūta (11 h)',
  type: { truck_diesel: 'Dīzeļa kravas auto', van_diesel: 'Dīzeļa furgons', truck_ev: 'Elektriskais kravas auto', van_ev: 'Elektriskais furgons' },
  team: {
    Orchestrator: 'Vadība', 'Dispatch Agent': 'Dispečere', 'Maintenance Agent': 'Apkope', 'Route Agent': 'Maršruti',
    'Fuel & Cost Agent': 'Degviela un izmaksas', 'GTM Agent': 'Klientu piesaiste',
  },
  role: { superadmin: 'Superadministrators', logistics_admin: 'Uzņēmuma administrators', employee: 'Dispečers', driver: 'Vadītājs', guest: 'Viesis' },
  rates: {
    pricing_diesel_eur_l: 'Dīzeļdegviela, € par litru', pricing_electricity_eur_kwh: 'Elektrība, € par kWh',
    pricing_driver_eur_h: 'Vadītājs, € stundā', pricing_toll_truck_eur_km: 'Ceļa nodevas, kravas auto, € par km',
    pricing_toll_van_eur_km: 'Ceļa nodevas, furgoni, € par km', pricing_margin_pct: 'Vēlamā peļņa, %',
  },
  order: { pending: 'Gaida', assigned: 'Piešķirts', loading: 'Iekraujas', in_transit: 'Ceļā', delivered: 'Piegādāts' },
  kind: { assign: 'Pasūtījumu piešķiršana', reroute: 'Maršruta maiņa', service_trip: 'Braucieni uz servisu', customer_notice: 'Ziņas klientiem' },
  serviceStatus: { overdue: 'nokavēts', 'due soon': 'drīz jāveic', unknown: 'nav zināms', ok: 'kārtībā' },
  vehicles: n => lv(n, 'transportlīdzeklis', 'transportlīdzekļi', 'transportlīdzekļu'), orders: n => lv(n, 'pasūtījums', 'pasūtījumi', 'pasūtījumu'),
  days: n => lv(n, 'diena', 'dienas', 'dienu'),
  minLate: n => `kavējas ${n} min`, onTime: 'laikā',
}
