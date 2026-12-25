// The fleet table and company setup from a file.
import { en } from '../lang.ts'

export const fleet = {
  title: 'Fleet', shown: (all: number, n: number) => `${en(all, 'vehicle', 'vehicles')}, ${n} shown`,
  updated: (source: string, s: number) => `${source}, updated ${s} s ago`, search: 'Search plate, driver or place', exportCsv: 'Export CSV',
  importFile: 'Import from file', importTitle: 'Company setup: import your vehicles, drivers and depots from a CSV or Excel file',
  filter: 'Filter by status', table: 'Vehicles', noMatch: 'No vehicles match. Try another filter or search.',
  col: {
    id: 'Vehicle', driver: 'Driver', status: 'Status', where: 'Where', next: 'Next stop, ETA', load: 'Load', energy: 'Fuel / charge',
    drive: 'Drive left', note: 'AI note',
  },
  type: 'Type', positionFrom: 'Position from', driveLeftH: 'Drive left h',
  at: (place: string) => `at ${place}`, near: (place: string) => `near ${place}`, last: (where: string) => `last ${where}`, freeNow: 'Free now',
  showOnMap: (id: string) => `Show ${id} on the map`, service: (state: string) => `Service ${state}`, noPosition: 'No position',
  loadPct: (pct: number) => `Load ${pct}%`, trackerSilent: 'The tracker does not say it',
  // ---------- company setup ----------
  setup: 'Company setup from a file',
  setupHelp: 'Import your own depots, vehicles and drivers from a CSV or Excel (.xlsx) file. You see every row and every problem first; nothing is saved until you press Save. Import depots first, then vehicles, then drivers.',
  whatToImport: 'What to import',
  kind: { depots: 'Depots', vehicles: 'Vehicles', drivers: 'Drivers' },
  kindHelp: {
    depots: 'Columns: name, lat, lon (key is optional).',
    vehicles: 'Columns: id (plate), type (diesel truck, diesel van, electric truck, electric van), home depot. Optional: driver, capacity kg, height m, width m, length m, weight kg, axles, odometer km.',
    drivers: 'Columns: name. Optional: vehicle (plate), phone, licence.',
  },
  firstRow: 'The first row names the columns.',
  replaceSamples: (n: number) => `Replace the ${en(n, 'sample vehicle', 'sample vehicles')} with the vehicles in this file`,
  replaceHelp: 'The sample vehicles leave the map and the fleet list. Orders they were on go back to the queue (a load on board is handed over where the vehicle is). This stays after a restart.',
  chooseFile: 'Choose a CSV or Excel file', chooseAnother: (name: string) => `${name} · choose another file`, reading: 'Reading…',
  tooBig: 'The file is too big (at most 1000 kB).',
  savedRows: (added: number, updated: number) => `Saved: ${added} new, ${updated} updated`, samplesRemoved: (n: number) => `${en(n, 'sample vehicle', 'sample vehicles')} removed`,
  issue: (row: number, column: string | null, text: string) => `Row ${row}${column ? `, ${column}` : ''}: ${text}`,
  notUsed: (columns: string) => `Columns not used: ${columns}`, errors: 'Errors', warnings: 'Warnings',
  fixThese: 'Fix these in the file, then choose it again. Nothing has been saved.', checkThese: "Check these (they don't stop the import)",
  row: 'Row',
  column: {
    key: 'key', name: 'name', lat: 'lat', lon: 'lon', id: 'id', type: 'type', home_depot: 'home depot', driver: 'driver', capacity_kg: 'capacity kg',
    vehicle_id: 'vehicle id', phone: 'phone', licence: 'licence',
  },
  fixToSave: 'Fix the errors to save',
  save: {
    depots: (n: number) => `Save ${en(n, 'depot', 'depots')}`, vehicles: (n: number) => `Save ${en(n, 'vehicle', 'vehicles')}`, drivers: (n: number) => `Save ${en(n, 'driver', 'drivers')}`,
  },
  saveAndRemove: (n: number, samples: number) => `Save ${en(n, 'vehicle', 'vehicles')} and remove ${en(samples, 'sample vehicle', 'sample vehicles')}`,
}
