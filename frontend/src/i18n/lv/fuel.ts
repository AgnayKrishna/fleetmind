// Latvian: needs a native-speaker check
import type { fuel as EN } from '../en/fuel.ts'
import { lv } from '../lang.ts'

const rows = (n: number) => lv(n, 'rinda', 'rindas', 'rindu')

export const fuel: typeof EN = {
  title: 'Degviela un serviss', vehicle: 'Auto', allVehicles: 'Visi transportlīdzekļi', importButton: 'Importēt degvielu vai nobraukumu', panel: 'Degviela un nobraukums',
  from: 'No', to: 'Līdz', whatToShow: 'Ko rādīt',
  tab: { vehicles: 'Pa auto', purchases: 'Pirkumi', mileage: 'Nobraukums', files: 'Importētie faili' },
  category: { all: 'Viss', fuel: 'Degviela', adblue: 'AdBlue', wash: 'Mazgāšana', toll: 'Ceļa nodevas', other: 'Cits' },
  cantLoad: why => `Neizdevās ielādēt degvielas datus: ${why}`,
  nothingYet: 'Vēl nekas nav importēts.', nothingAdmin: 'Importējiet failu no degvielas karšu uzņēmuma vai odometra rādījumu sarakstu.',
  nothingOther: admin => `Degvielas karšu un nobraukuma failus var importēt: ${admin}.`, nothingInPeriod: 'Šajā periodā nekā nav.',
  noReadings: 'Šajā periodā nav odometra rādījumu.', noFiles: 'Failu vēl nav.',
  col: {
    fills: 'Uzpildes', fuel: 'Degviela', distance: 'Attālums', per100: 'Uz 100 km', cost: 'Degvielas izmaksas', other: 'Citas izmaksas', perKm: 'Degviela par km',
    date: 'Datums', product: 'Produkts', quantity: 'Daudzums', amount: 'Summa', station: 'Stacija', card: 'Karte', odometer: 'Odometrs',
    file: 'Fails', what: 'Kas', rows: 'Rindas', already: 'Jau bija', leftOut: 'Izlaistas', imported: 'Importēts', undo: 'Atsaukt', row: 'Rinda',
  },
  litres: x => `${x} l`, kwh: x => `${x} kWh`, check: 'Pārbaudiet', refund: 'Atmaksa',
  range: (a, b, all) => `${a}–${b} no ${all}`, newer: 'Jaunāki', older: 'Vecāki',
  fuelCard: 'Degvielas karte', mileage: 'Nobraukums', undone: 'Atsaukts', takeOut: 'Izņemt tā rindas', undoOf: file => `Atsaukt importu: ${file}`,
  rowsGone: (n, file) => `${file}: izņemtas rindas (${n})`,

  importHelp: 'Izvēlieties CSV vai Excel (.xlsx) failu. Vispirms redzēsiet katru rindu un katru problēmu; nekas netiek saglabāts, kamēr nenospiežat “Saglabāt”. Viens fails netiek ieskaitīts divreiz.',
  whatToImport: 'Ko importēt',
  kindHelp: {
    fuel: 'Fails no degvielas karšu uzņēmuma. Vajag datumu, numurzīmi, litrus (vai kWh) un summu. Izmanto arī odometru, produktu, staciju un valūtu.',
    mileage: 'Odometra rādījumi. Vajag datumu, numurzīmi un odometru.',
  },
  columnNames: 'Kolonnu nosaukumi var būt angliski, latviski vai krieviski.',
  tooBig: 'Fails ir par lielu (ne vairāk kā 1000 kB). Sadaliet to īsākos periodos.',
  chooseFile: 'Izvēlieties CSV vai Excel failu', chooseAnother: name => `${name} · izvēlēties citu failu`, working: 'Apstrādā…',
  savedRows: (n, already, odometers) =>
    `Saglabāts: ${rows(n)}${already ? `, jau bija ${already}` : ''}${odometers ? `. Jauns odometra rādījums: ${odometers} auto` : ''}`,
  issue: (row, column, text) => `${row}. rinda${column ? `, ${column}` : ''}: ${text}`, more: n => `un vēl ${n}`,
  datesHow: 'Kā šajā failā rakstīti datumi?', choose: 'Izvēlieties', dayFirst: 'Vispirms diena: 31/12/2026', monthFirst: 'Vispirms mēnesis: 12/31/2026',
  decimalHow: 'Kāda zīme ir pirms decimāldaļas?', comma: 'Komats: 12,50', point: 'Punkts: 12.50',
  notUsed: columns => `Neizmantotās kolonnas: ${columns}`,
  errors: 'Kļūdas: šīs rindas tiek izlaistas', warnings: 'Pārbaudiet: šīs rindas tiek saglabātas', duplicates: 'Jau ir: otrreiz netiek ieskaitītas',
  firstRows: (shown, all) => `Redzamas pirmās ${shown} no ${all} rindām. Pārbaudītas ir visas.`,
  nothingNew: 'Nav nekā jauna, ko saglabāt', saveRows: (n, left) => `Saglabāt: ${rows(n)}${left ? `, izlaist ${left}` : ''}`,

  service: 'Servisa atgādinājumi', which: 'Kuri atgādinājumi', due: n => `Jāveic (${n})`, allOf: n => `Visi (${n})`, addReminder: 'Pievienot atgādinājumu',
  noReminders: 'Atgādinājumu vēl nav.', noRemindersHelp: 'Pievienojiet eļļas maiņu, tehnisko apskati vai apdrošināšanu pēc km vai datuma.',
  nothingDue: 'Pašlaik nekas nav jāveic.', nothingDueHelp: 'Pārējos atgādinājumus redzēsiet, nospiežot “Visi”.',
  status: { overdue: 'Nokavēts', 'due soon': 'Drīz jāveic', unknown: 'Nav zināms', ok: 'Kārtībā' },
  what: 'Kas', statusTitle: 'Statuss', when: 'Kad', lastDone: 'Pēdējoreiz', actions: 'Darbības', done: 'Izdarīts', change: 'Mainīt',
  showOnMap: id => `Rādīt kartē: ${id}`, isDone: (name, id) => `${id}: ${name}, izdarīts`, changeOf: (name, id) => `Mainīt: ${name}, ${id}`,
  on: day => `Datums: ${day}`, every: parts => `Ik pēc ${parts.join(' vai ')}`, months: n => `${n} mēn.`,
  changeFor: id => `Mainīt atgādinājumu: ${id}`, addTitle: 'Pievienot servisa atgādinājumu',
  addHelp: 'Kad termiņš tuvosies, to redzēsiet šeit un sadaļā “Jāizlemj jums”. FleetMind pats neko nepiesaka.',
  names: ['Eļļas maiņa', 'Riepas', 'Bremzes', 'Tehniskā apskate', 'Apdrošināšana', 'Tahogrāfa pārbaude'],
  byKm: 'Ik pēc noteikta km vai mēnešu skaita', byDate: 'Noteiktā datumā', date: 'Datums', warnDays: 'Brīdināt dienas iepriekš', empty30: 'Tukšs: 30 dienas',
  everyKm: 'Ik pēc, km', everyMonths: 'Ik pēc, mēneši', firstCounts: 'Ja norādīti abi, skaitās tas, kas pienāk pirmais.', lastKm: 'Pēdējoreiz veikts pie, km',
  odometerNow: km => `Odometrs tagad: ${km}`, odometerUnknown: 'Odometra rādījums vēl nav zināms. Importējiet nobraukuma failu.',
  lastDate: 'Pēdējoreiz veikts', warnKm: 'Brīdināt km iepriekš', emptyAuto: 'Tukšs: iestatīs automātiski',
  saved: id => `Atgādinājums saglabāts: ${id}`, removed: (name, id) => `${id}: noņemts atgādinājums “${name}”`, yesRemove: 'Jā, noņemt',
  nextDateHelp: 'Norādiet nākamo datumu.', restartHelp: 'No šī brīža atskaite sākas no jauna.', doneOn: 'Kad veikts', emptyToday: 'Tukšs: šodien', nextDate: 'Nākamais datums',
  odometerAt: 'Odometrs servisa brīdī, km', odometerAtOptional: 'Odometrs servisa brīdī, km (nav obligāts)', markDone: 'Atzīmēt kā izdarītu',
}
