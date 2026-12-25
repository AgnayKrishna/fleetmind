// Latvian: needs a native-speaker check
import type { privacy as EN } from '../en/privacy.ts'
import { lv } from '../lang.ts'

export const privacy: typeof EN = {
  title: 'Dati un privātums', help: 'Cik ilgi dati tiek glabāti un ko darīt, ja kāds lūdz savus datus vai to dzēšanu.',
  cantLoad: why => `Neizdevās ielādēt: ${why}`,
  keptTitle: 'Cik ilgi dati tiek glabāti',
  keptHelp: 'Vecāki dati tiek dzēsti katru nakti. Rezerves kopijās dzēstie dati paliek vēl aptuveni 8 nedēļas. Termiņi vēl jāpārbauda juristam.',
  days: n => lv(n, 'diena', 'dienas', 'dienu'), soon: 'Dzēš, tiklīdz vairs nav vajadzīgi', noLimit: 'Automātiski netiek dzēsti',
  locationDays: 'Atrašanās vietu vēsture, dienas', daysSaved: 'Atrašanās vietu vēstures termiņš saglabāts',
  what: {
    locations: 'Atrašanās vietu vēsture', photos: 'Piegādes foto, saņēmēju vārdi un piezīmes', login_addresses: 'Pieslēgšanās tīkla adreses',
    audit_log: 'Darbību žurnāls', ai_calls: 'MI izsaukumu saraksts', decisions: 'Lēmumu žurnāls un pārskatu skaitļi', sessions: 'Beigušās pieslēgšanās sesijas',
    telegram: 'Noņemto lietotāju Telegram saites', invoices: 'Rēķini', orders: 'Pasūtījumi, degvielas kartes un nobraukums', accounts: 'Lietotāju konti',
  },
  exportTitle: 'Visi jūsu uzņēmuma dati', exportHelp: 'ZIP fails ar visām tabulām, arī ar cenām. Bez parolēm un atslēgām. Glabājiet to drošā vietā.',
  withPhotos: 'Ar piegādes foto', download: 'Lejupielādēt', preparing: 'Sagatavo…', cantDownload: why => `Neizdevās lejupielādēt failu: ${why}`,
  driverTitle: 'Viens vadītājs', driver: 'Vadītājs', choose: 'Izvēlieties vadītāju', noDrivers: 'Vadītāju kontu nav.', disabled: 'bloķēts',
  driverHelp: 'Lejupielādējiet visu, kas FleetMind ir par vadītāju, vai neatgriezeniski izdzēsiet vadītāju.',
  downloadDriver: 'Lejupielādēt datus', deleteDriver: 'Dzēst šo vadītāju',
  deleteTitle: name => `Vai dzēst: ${name}?`,
  deleteHelp: 'To nevar atsaukt. Tiek dzēsts vadītāja konts, tālruņa numurs, vadītāja apliecība, Telegram saite, ziņas un atrašanās vietu vēsture.',
  stays: 'Pasūtījumi, rēķini un piegādes foto paliek, bet bez vadītāja vārda.',
  shared: 'Ja to pašu auto lieto vēl kāds vadītājs, šī laika atrašanās vietu vēsture tiek dzēsta abiem.',
  otherNames: names => `Šie vārdi pie tā paša auto paliek, jo nav droši zināms, kam tie pieder: ${names}.`,
  onJob: id => `Vadītāja auto pilda pasūtījumu ${id}. Pagaidiet, līdz tas ir piegādāts.`,
  typeName: name => `Lai apstiprinātu, ierakstiet: ${name}`, deleteForGood: 'Dzēst neatgriezeniski', deletedDriver: 'Vadītājs izdzēsts',
  disable: 'Bloķēt', disableOf: name => `Bloķēt: ${name}`, enable: 'Atbloķēt', enableOf: name => `Atbloķēt: ${name}`,
  deleteCompany: 'Dzēst', deleteOf: name => `Dzēst: ${name}`,
  disableTitle: name => `Vai bloķēt: ${name}?`,
  disableHelp: 'Visi šī uzņēmuma lietotāji tiek izrakstīti un nevar pieslēgties. Nekas netiek dzēsts, un vēlāk varat atbloķēt.',
  companyHelp: 'To nevar atsaukt. Tiek dzēsti visi šī uzņēmuma lietotāji, pasūtījumi, rēķini, foto un iestatījumi. Ja administratoram vēl vajag datu kopiju, vispirms atbloķējiet uzņēmumu.',
  disabledDone: name => `${name}: bloķēts`, enabledDone: name => `${name}: atkal aktīvs`, deletedDone: name => `${name}: izdzēsts`,
  notFinished: 'Dzēšana netika pabeigta. Dzēsiet vēlreiz.',
}
