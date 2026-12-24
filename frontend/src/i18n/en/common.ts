// Words used on more than one screen: buttons, statuses, roles, units.
import { en } from '../lang.ts'

export const common = {
  close: 'Close', cancel: 'Cancel', send: 'Send', done: 'Done', save: 'Save', copied: 'Copied', loading: 'Loading…',
  tryAgain: 'Try again', show: 'Show', saving: 'Saving…', undo: 'Undo', back: 'Back', choose: 'Choose…', all: 'All', none: 'none',
  remove: 'Remove', edit: 'Edit', yes: 'yes', no: 'no', retry: 'Retry',
  language: 'Language',
  sampleData: 'Sample data', sampleTitle: 'Made-up stations and prices until real data is connected',
  you: 'You', people: 'People', exclVat: 'excl. VAT',
  h: 'h', min: 'min', km: 'km', kg: 'kg',
  noConnection: 'No connection. Try again.', cantReach: "Can't reach the backend.",
  updating: 'The server is being updated', error: (status: number) => `Error ${status}`,
  demoKey: 'This demo is locked for changes. Demo password:',

  status: { route: 'On route', loading: 'Loading', parked: 'Parked', risk: 'Delay risk', act: 'Act now', nosignal: 'No signal' },
  noPosition: 'No position yet', noSignalSince: (at: string) => `No signal since ${at}`,
  liveGps: 'Live GPS', simulation: 'Simulation',
  doing: {
    to_pickup: 'Driving to pickup', to_dropoff: 'Delivering', to_depot: 'Back to depot', to_fuel: 'To fuel or charger',
    routing: 'Planning route', loading: 'Loading', unloading: 'Unloading', idle: 'Free', break: 'Driver break',
    refuel: 'Refuelling or charging', broken: 'Broken down', service: 'In service',
  },
  nightRest: 'Night rest (11 h)',
  type: { truck_diesel: 'Diesel truck', van_diesel: 'Diesel van', truck_ev: 'Electric truck', van_ev: 'Electric van' },
  team: {
    Orchestrator: 'Lead', 'Dispatch Agent': 'Dispatch', 'Maintenance Agent': 'Maintenance', 'Route Agent': 'Routes',
    'Fuel & Cost Agent': 'Fuel and cost', 'GTM Agent': 'Sales outreach',
  },
  role: { superadmin: 'Super admin', logistics_admin: 'Company admin', employee: 'Dispatcher', driver: 'Driver', guest: 'Guest' },
  rates: {
    pricing_diesel_eur_l: 'Diesel, € per litre', pricing_electricity_eur_kwh: 'Electricity, € per kWh',
    pricing_driver_eur_h: 'Driver, € per hour', pricing_toll_truck_eur_km: 'Tolls trucks, € per km',
    pricing_toll_van_eur_km: 'Tolls vans, € per km', pricing_margin_pct: 'Target margin, %',
  },
  order: { pending: 'Pending', assigned: 'Assigned', loading: 'Loading', in_transit: 'In transit', delivered: 'Delivered' },
  kind: { assign: 'Assigning orders', reroute: 'Reroutes', service_trip: 'Service trips', customer_notice: 'Customer notices' },
  serviceStatus: { overdue: 'overdue', 'due soon': 'due soon', unknown: 'unknown', ok: 'ok' },
  vehicles: (n: number) => en(n, 'vehicle', 'vehicles'), orders: (n: number) => en(n, 'order', 'orders'),
  days: (n: number) => en(n, 'day', 'days'),
  minLate: (n: number) => `${n} min late`, onTime: 'on time',
}
