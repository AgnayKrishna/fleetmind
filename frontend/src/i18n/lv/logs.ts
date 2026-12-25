// Latvian: needs a native-speaker check
import type { logs as EN } from '../en/logs.ts'
import { lv } from '../lang.ts'

export const logs: typeof EN = {
  audit: {
    title: 'Darbību žurnāls',
    help: 'Kas un ko ir darījis jūsu uzņēmumā. Ierakstus neviens nevar labot. Pēc gada tie tiek dzēsti.',
    helpStaff: 'Kas un ko ir darījis. Cenas un summas ir paslēptas. Ierakstus neviens nevar labot. Pēc gada tie tiek dzēsti.',
    company: 'Uzņēmums', staffOnly: 'FleetMind darbinieki',
    person: 'Lietotājs', everyone: 'Visi', support: 'FleetMind atbalsts', ai: 'MI komanda', unknown: 'Nezināms lietotājvārds',
    kind: 'Veids', allKinds: 'Viss', from: 'No', to: 'Līdz',
    time: 'Laiks', who: 'Kas', what: 'Darbība', target: 'Objekts', details: 'Sīkāk',
    address: ip => `Tīkla adrese: ${ip}`,
    empty: 'Šai izvēlei ierakstu nav.', more: 'Rādīt vēl',
    csv: 'Lejupielādēt CSV', preparing: 'Sagatavo…',
    cantLoad: why => `Neizdevās ielādēt žurnālu: ${why}`, cantDownload: why => `Neizdevās lejupielādēt failu: ${why}`,
    kinds: {
      login: 'Pieslēgšanās', user: 'Lietotāji', company: 'Uzņēmumi', settings: 'Iestatījumi', money: 'Cenas un rēķini', approval: 'Apstiprinājumi un atsaukšana',
      ai: 'MI darbības', order: 'Pasūtījumi', export: 'Lejupielādes', import: 'Importi', tracker: 'GPS ierīces', telegram: 'Telegram',
    },
    actions: {
      'login.ok': 'Pieslēdzās', 'login.failed': 'Neveiksmīga pieslēgšanās', 'login.out': 'Izrakstījās', 'login.out_everywhere': 'Izrakstījās visās ierīcēs',
      'user.create': 'Pievienots lietotājs', 'user.change': 'Mainīts lietotājs', 'user.disable': 'Lietotājs bloķēts', 'user.enable': 'Lietotājs atbloķēts',
      'user.temporary_password': 'Iestatīta pagaidu parole', 'user.own_password': 'Nomainīta sava parole', 'user.trucks': 'Mainīti piešķirtie auto',
      'user.delete': 'Vadītājs neatgriezeniski izdzēsts', 'export.company': 'Lejupielādēti visi uzņēmuma dati', 'export.driver': 'Lejupielādēti vadītāja dati',
      'company.disable': 'Uzņēmums bloķēts', 'company.enable': 'Uzņēmums atbloķēts', 'company.delete': 'Uzņēmums neatgriezeniski izdzēsts',
      'company.create':'Izveidots uzņēmums', 'company.view': 'Atvērts uzņēmums', 'settings.change': 'Mainīts iestatījums',
      'money.rates': 'Mainīta likme', 'money.price': 'Noteikta pasūtījuma cena', 'money.invoice': 'Izrakstīts rēķins',
      'approval.approved': 'Apstiprināts', 'approval.rejected': 'Noraidīts', 'approval.undo': 'Atsaukta MI darbība', 'approval.redo': 'Atjaunota MI darbība',
      'ai.assign': 'Piešķirts pasūtījums', 'ai.reroute': 'Mainīts maršruts', 'ai.service_trip': 'Auto nosūtīts uz servisu',
      'ai.customer_notice': 'Klienti brīdināti par kavēšanos', 'ai.action': 'Izpildīta darbība bez jautāšanas',
      'order.create': 'Izveidots pasūtījums', 'order.assign': 'Piešķirts pasūtījums', 'order.loaded': 'Pasūtījums iekrauts', 'order.delivered': 'Pasūtījums piegādāts',
      'order.sample_add': 'Pievienoti parauga pasūtījumi', 'order.sample_remove': 'Noņemti parauga pasūtījumi',
      'export.invoice': 'Atvērts vai lejupielādēts rēķins', 'export.savings': 'Lejupielādēts ietaupījumu pārskats', 'export.audit': 'Lejupielādēts šis žurnāls',
      'import.depots': 'Importētas bāzes', 'import.vehicles': 'Importēti transportlīdzekļi', 'import.drivers': 'Importēti vadītāji',
      'import.fuel': 'Importēti degvielas karšu dati', 'import.mileage': 'Importēti odometra rādījumi', 'import.undo': 'Atsaukts imports',
      'tracker.connect': 'Pieslēgts GPS konts', 'tracker.match': 'Transportlīdzekļi savienoti ar GPS', 'tracker.disconnect': 'Atvienots GPS konts',
      'tracker.device_add': 'Pievienota GPS ierīce', 'tracker.device_remove': 'Noņemta GPS ierīce',
      'telegram.code': 'Izveidots Telegram kods', 'telegram.connect': 'Pieslēgts Telegram', 'telegram.disconnect': 'Atvienots Telegram',
    },
  },

  costs: {
    title: 'MI izmaksas',
    help: 'Katrs Claude izsaukums: kurš uzņēmums, kāpēc un cik tas maksāja. Jautājumi un atbildes netiek glabāti.',
    month: 'Mēnesis', cantLoad: why => `Neizdevās ielādēt MI izmaksas: ${why}`, empty: 'Šajā mēnesī Claude nav izsaukts.',
    company: 'Uzņēmums', day: 'Diena', reason: 'Iemesls', calls: 'Izsaukumi', failed: 'Nederīgi', overLimit: 'Apturēti limita dēļ', tokens: 'Tokeni', cost: 'Izmaksas',
    what: 'Kas notika', times: 'Reizes', total: 'Kopā',
    subscription: usd => `No tā ${usd} izmantoti FleetMind paša Claude abonementā: skaitīts pēc cenrāža, par katru izsaukumu atsevišķi nav jāmaksā.`,
    perCompany: 'Pa uzņēmumiem', perDay: 'Pa dienām', perReason: 'Kāpēc jautāts Claude', failures: 'Izsaukumi bez derīgas atbildes',
    reasons: { breakdown: 'Bojājums', urgent_order: 'Steidzams pasūtījums', 'order message': 'Pasūtījuma ziņa', chat: 'Čats', 'sales draft': 'Pārdošanas e-pasta melnraksts' },
    outcomes: {
      open: 'Vēl notiek vai pārtraukts pārstartējot', rejected: 'Atbilde neizturēja pārbaudi', refused: 'Claude atteicās', timeout: 'Atbilde nepienāca laikā', error: 'Kļūda',
      cap: 'Sasniegts dienas limits',
    },
    today: (spent, cap) => `Šodien iztērēts: ${spent} no ${cap}`,
    todayOff: spent => `Šodien iztērēts: ${spent}. Claude jūsu uzņēmumam ir izslēgts.`,
    todayCalls: (n, failed) => `${lv(n, 'izsaukums', 'izsaukumi', 'izsaukumu')}${failed ? `, bez derīgas atbildes: ${failed}` : ''}. Pusnaktī skaitīšana sākas no jauna.`,
    todayStopped: 'Šodien limits ir sasniegts, tāpēc atbildēja noteikumi.',
    todayAlsoChat: 'Arī čats tiek ieskaitīts.',
  },
}
