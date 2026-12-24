// Fuel and service: reminders, fuel card and mileage data, and the import of those files.
import { en } from '../lang.ts'

const vehicles = (n: number) => en(n, 'vehicle', 'vehicles'), rows = (n: number) => en(n, 'row', 'rows')

export const fuel = {
  title: 'Fuel and service', vehicle: 'Vehicle', allVehicles: 'All vehicles', importButton: 'Import fuel or mileage', panel: 'Fuel and mileage',
  from: 'From', to: 'To', whatToShow: 'What to show',
  tab: { vehicles: 'Per vehicle', purchases: 'Purchases', mileage: 'Mileage', files: 'Imported files' },
  category: { all: 'Everything', fuel: 'Fuel', adblue: 'AdBlue', wash: 'Washing', toll: 'Tolls', other: 'Other' },
  cantLoad: (why: string) => `Couldn't load the fuel data: ${why}`,
  nothingYet: 'Nothing imported yet.', nothingAdmin: 'Import the file from your fuel card company, or a list of odometer readings.',
  nothingOther: (admin: string) => `${admin} can import fuel card and mileage files.`, nothingInPeriod: 'Nothing in this period.',
  noReadings: 'No odometer readings in this period.', noFiles: 'No files yet.',
  col: {
    fills: 'Fills', fuel: 'Fuel', distance: 'Distance', per100: 'Per 100 km', cost: 'Fuel cost', other: 'Other costs', perKm: 'Fuel per km',
    date: 'Date', product: 'Product', quantity: 'Quantity', amount: 'Amount', station: 'Station', card: 'Card', odometer: 'Odometer',
    file: 'File', what: 'What', rows: 'Rows', already: 'Already there', leftOut: 'Left out', imported: 'Imported', undo: 'Undo', row: 'Row',
  },
  litres: (x: string) => `${x} L`, kwh: (x: string) => `${x} kWh`, check: 'Check', refund: 'Refund',
  range: (a: number, b: number, all: number) => `${a} to ${b} of ${all}`, newer: 'Newer', older: 'Older',
  fuelCard: 'Fuel card', mileage: 'Mileage', undone: 'Undone', takeOut: 'Take its rows out', undoOf: (file: string) => `Undo the import of ${file}`,
  rowsGone: (n: number, file: string) => `${file}: ${rows(n)} taken out`,

  // ---------- import ----------
  importHelp: "Choose a CSV or Excel (.xlsx) file. You see every row and every problem first; nothing is saved until you press Save. The same file can't count twice.",
  whatToImport: 'What to import',
  kindHelp: {
    fuel: 'The file from your fuel card company. It needs the date, number plate, litres (or kWh) and amount. The odometer, product, station and currency are used too.',
    mileage: 'Odometer readings. It needs the date, number plate and odometer.',
  },
  columnNames: 'English, Latvian and Russian column names work.',
  tooBig: 'The file is too big (at most 1000 kB). Split it into shorter periods.',
  chooseFile: 'Choose a CSV or Excel file', chooseAnother: (name: string) => `${name} · choose another file`, working: 'Working…',
  savedRows: (n: number, already: number, odometers: number) =>
    `Saved ${rows(n)}${already ? `, ${already} already there` : ''}${odometers ? `. New odometer for ${vehicles(odometers)}` : ''}`,
  issue: (row: number, column: string | null, text: string) => `Row ${row}${column ? `, ${column}` : ''}: ${text}`, more: (n: number) => `and ${n} more`,
  datesHow: 'How are dates written in this file?', choose: 'Choose', dayFirst: 'Day first: 31/12/2026', monthFirst: 'Month first: 12/31/2026',
  decimalHow: 'Which sign is before the decimals?', comma: 'Comma: 12,50', point: 'Point: 12.50',
  notUsed: (columns: string) => `Columns not used: ${columns}`,
  errors: 'Errors: these rows are left out', warnings: 'Check these: the rows are saved', duplicates: 'Already there: not counted again',
  firstRows: (shown: number, all: number) => `The first ${shown} of ${all} rows are shown. All of them are checked.`,
  nothingNew: 'Nothing new to save', saveRows: (n: number, left: number) => `Save ${rows(n)}${left ? `, leave out ${left}` : ''}`,

  // ---------- service reminders ----------
  service: 'Service reminders', which: 'Which reminders', due: (n: number) => `Due (${n})`, allOf: (n: number) => `All (${n})`, addReminder: 'Add reminder',
  noReminders: 'No reminders yet.', noRemindersHelp: 'Add oil changes, inspections or insurance, by km or by date.',
  nothingDue: 'Nothing is due.', nothingDueHelp: 'Press All to see the other reminders.',
  status: { overdue: 'Overdue', 'due soon': 'Due soon', unknown: 'Not known', ok: 'OK' },
  what: 'What', statusTitle: 'Status', when: 'When', lastDone: 'Last done', actions: 'Actions', done: 'Done', change: 'Change',
  showOnMap: (id: string) => `Show ${id} on the map`, isDone: (name: string, id: string) => `${name} of ${id} is done`, changeOf: (name: string, id: string) => `Change ${name} of ${id}`,
  on: (day: string) => `On ${day}`, every: (parts: string[]) => `Every ${parts.join(' or ')}`, months: (n: number) => en(n, 'month', 'months'),
  changeFor: (id: string) => `Change the reminder for ${id}`, addTitle: 'Add a service reminder',
  addHelp: 'You see it here and in "Needs you" when it is due soon. FleetMind never books anything.',
  names: ['Oil change', 'Tyres', 'Brakes', 'Technical inspection', 'Insurance', 'Tachograph check'],
  byKm: 'Every so many km or months', byDate: 'On one date', date: 'Date', warnDays: 'Warn days before', empty30: 'Empty: 30 days',
  everyKm: 'Every, km', everyMonths: 'Every, months', firstCounts: 'With both, the first one counts.', lastKm: 'Last done at, km',
  odometerNow: (km: string) => `Odometer now: ${km}`, odometerUnknown: 'The odometer isn’t known yet. Import a mileage file.',
  lastDate: 'Last done on', warnKm: 'Warn km before', emptyAuto: 'Empty: set for you',
  saved: (id: string) => `Reminder saved for ${id}`, removed: (name: string, id: string) => `${name} removed from ${id}`, yesRemove: 'Yes, remove it',
  nextDateHelp: 'Give the next date.', restartHelp: 'The countdown starts again from here.', doneOn: 'Done on', emptyToday: 'Empty: today', nextDate: 'Next date',
  odometerAt: 'Odometer at the service, km', odometerAtOptional: 'Odometer at the service, km (optional)', markDone: 'Mark as done',
}
