// Latvian: needs a native-speaker check
import type { fleet as EN } from '../en/fleet.ts'
import { lv } from '../lang.ts'

const samples = (n: number) => lv(n, 'parauga transportlīdzeklis', 'parauga transportlīdzekļi', 'parauga transportlīdzekļu')

export const fleet: typeof EN = {
  title: 'Autoparks', shown: (all, n) => `${lv(all, 'transportlīdzeklis', 'transportlīdzekļi', 'transportlīdzekļu')}, redzami ${n}`,
  updated: (source, s) => `${source}, atjaunots pirms ${s} s`, search: 'Meklēt numuru, vadītāju vai vietu', exportCsv: 'Eksportēt CSV',
  importFile: 'Importēt no faila', importTitle: 'Uzņēmuma iestatīšana: importējiet transportlīdzekļus, vadītājus un bāzes no CSV vai Excel faila',
  filter: 'Filtrēt pēc statusa', table: 'Transportlīdzekļi', noMatch: 'Nekas neatbilst. Izmēģiniet citu filtru vai meklējumu.',
  col: {
    id: 'Auto', driver: 'Vadītājs', status: 'Statuss', where: 'Kur', next: 'Nākamā pietura, laiks', load: 'Krava', energy: 'Degviela / uzlāde',
    drive: 'Var braukt', note: 'MI piezīme',
  },
  type: 'Veids', positionFrom: 'Pozīcijas avots', driveLeftH: 'Var braukt, h',
  at: place => `vieta: ${place}`, near: place => `netālu: ${place}`, last: where => `pēdējā ${where}`, freeNow: 'Tagad brīvs',
  showOnMap: id => `Rādīt kartē: ${id}`, service: state => `Serviss: ${state}`, noPosition: 'Nav pozīcijas',
  loadPct: pct => `Krava ${pct}%`, trackerSilent: 'GPS ierīce to neziņo',
  setup: 'Uzņēmuma iestatīšana no faila',
  setupHelp: 'Importējiet savas bāzes, transportlīdzekļus un vadītājus no CSV vai Excel (.xlsx) faila. Vispirms redzēsiet katru rindu un katru problēmu; nekas netiek saglabāts, kamēr nenospiežat “Saglabāt”. Vispirms importējiet bāzes, tad transportlīdzekļus, tad vadītājus.',
  whatToImport: 'Ko importēt',
  kind: { depots: 'Bāzes', vehicles: 'Transportlīdzekļi', drivers: 'Vadītāji' },
  kindHelp: {
    depots: 'Kolonnas: name, lat, lon (key nav obligāta).',
    vehicles: 'Kolonnas: id (numurzīme), type (diesel truck, diesel van, electric truck, electric van), home depot. Nav obligātas: driver, capacity kg, height m, width m, length m, weight kg, axles, odometer km.',
    drivers: 'Kolonnas: name. Nav obligātas: vehicle (numurzīme), phone, licence.',
  },
  firstRow: 'Pirmajā rindā ir kolonnu nosaukumi (angliski).',
  replaceSamples: n => `Aizstāt paraugus (${n}) ar transportlīdzekļiem no šī faila`,
  replaceHelp: 'Parauga transportlīdzekļi pazudīs no kartes un saraksta. To pasūtījumi atgriezīsies rindā (iekrauta krava tiek nodota tur, kur auto atrodas). Tas paliek spēkā arī pēc pārstartēšanas.',
  chooseFile: 'Izvēlieties CSV vai Excel failu', chooseAnother: name => `${name} · izvēlēties citu failu`, reading: 'Nolasa…',
  tooBig: 'Fails ir par lielu (ne vairāk kā 1000 kB).',
  savedRows: (added, updated) => `Saglabāts: jauni ${added}, atjaunināti ${updated}`, samplesRemoved: n => `noņemti: ${samples(n)}`,
  issue: (row, column, text) => `${row}. rinda${column ? `, ${column}` : ''}: ${text}`,
  notUsed: columns => `Neizmantotās kolonnas: ${columns}`, errors: 'Kļūdas', warnings: 'Brīdinājumi',
  fixThese: 'Izlabojiet šo failā un izvēlieties to vēlreiz. Nekas nav saglabāts.', checkThese: 'Pārbaudiet šo (importu tas neaptur)',
  row: 'Rinda',
  column: {
    key: 'atslēga', name: 'nosaukums', lat: 'platums', lon: 'garums', id: 'numurs', type: 'veids', home_depot: 'bāze', driver: 'vadītājs', capacity_kg: 'celtspēja, kg',
    vehicle_id: 'auto', phone: 'tālrunis', licence: 'kategorija',
  },
  fixToSave: 'Lai saglabātu, izlabojiet kļūdas',
  save: {
    depots: n => `Saglabāt: ${lv(n, 'bāze', 'bāzes', 'bāzu')}`, vehicles: n => `Saglabāt: ${lv(n, 'transportlīdzeklis', 'transportlīdzekļi', 'transportlīdzekļu')}`,
    drivers: n => `Saglabāt: ${lv(n, 'vadītājs', 'vadītāji', 'vadītāju')}`,
  },
  saveAndRemove: (n, old) => `Saglabāt (${n}) un noņemt paraugus (${old})`,
}
