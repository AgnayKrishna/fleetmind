// Latvian: needs a native-speaker check
import type { platform as EN } from '../en/platform.ts'
import { lv } from '../lang.ts'

const calls = (n: number) => lv(n, 'izsaukums', 'izsaukumi', 'izsaukumu')

export const platform: typeof EN = {
  health: { ok: 'Kārtībā', watch: 'Jāpieskata', act: 'Rīkojieties', trial: 'Izmēģinājums' },
  plan: { Full: 'Pilnais', 'On Mapon': 'Ar Mapon', Trial: 'Izmēģinājums', Founding: 'Pirmie klienti', Demo: 'Demonstrācija' }, phoneApp: 'Telefona lietotne',
  noKey: 'Atslēga nav iestatīta', ready: 'Gatavs, maršrutu vēl nav', standby: 'Rezervē', okFailed: (ok, failed) => `izdevās ${ok}, neizdevās ${failed}`,
  totals: 'Platformas kopsavilkums',
  tile: {
    companies: 'Uzņēmumi', vehicles: 'Pieslēgtie auto', revenue: 'Mēneša ieņēmumi', aiCost: 'MI izmaksas kopš palaišanas', decisions: 'MI lēmumi šodien', uptime: 'Pieejamība, 30 dienas',
  },
  plusSamples: n => `un ${lv(n, 'parauga rinda', 'parauga rindas', 'parauga rindu')} zemāk`, brokenNow: n => `tagad salūzuši: ${n}`, silent: n => `bez signāla: ${n}`,
  reporting: 'visi ziņo', simulated: 'simulācija', vsLastMonth: sum => `${sum} pret iepriekšējo mēnesi`,
  apiCalls: n => `Claude API: ${calls(n)}`, rulesFree: 'noteikumu režīms, bez API izmaksām', claudeCode: 'Claude Code režīms',
  undone: n => `lietotāji atsauca: ${n}`, incidents: n => lv(n, 'incidents', 'incidenti', 'incidentu'),
  integrations: 'Integrācijas',
  service: { tomtom: 'TomTom maršruti', here: 'HERE (rezerve)', osrm: 'OSRM (vienkārši ceļi)', weather: 'Open-Meteo laikapstākļi', claude: 'Claude', telegram: 'Telegram bots' },
  weatherDefault: 'Neatbild, izmanto noklusējumu', weatherOk: text => `Darbojas, ${text}`, claudeOff: 'Izslēgts, strādā tikai noteikumi',
  claudeErrors: n => `Kļūdas: ${n}`, claudeOk: n => `Darbojas, ${calls(n)}`, notConnected: 'Vēl nav pieslēgts',
  attention: 'Jāpievērš uzmanība',
  aiDown: company => `${company}: MI komanda neatbild`, rulesRun: why => `${why}. Noteikumi turpina darboties.`,
  basicRoutes: n => `Maršruti, kas aprēķināti taisnā līnijā: ${n}`, basicRoutesHelp: 'Neviens maršrutu pakalpojums par tiem neatbildēja. Vadītājiem jāpārbauda tiltu augstums.',
  waiting: (n, company) => `${company}: gaida ${lv(n, 'lēmums', 'lēmumi', 'lēmumu')}`, waitingHelp: admin => `Izlemj ${admin} vai dispečeri. Jūs varat skatīties, bet ne lemt.`,
  undoRate: (company, pct) => `${company}: atsaukti ${pct}% lēmumu`, undoRateHelp: 'Parasti ir zem 6%. Iespējams, dispečeram vajag citus limitus.',
  trialEnds: (company, days) => `${company}: izmēģinājums beidzas pēc ${days} d.`, trialHelp: (decisions, undone) => `Lēmumi dienā: ${decisions}, atsaukti: ${undone}. Labs brīdis piezvanīt.`,
  customers: 'Klientu uzņēmumi', companies: 'Uzņēmumi', filter: 'Filtrēt uzņēmumus', filters: { all: 'Visi', ok: 'Kārtībā', watch: 'Jāpaskatās', trial: 'Izmēģinājumi' },
  col: {
    company: 'Uzņēmums', plan: 'Plāns', vehicles: 'Auto', monthly: 'Mēnesī', tracker: 'GPS dati', decisions: 'MI lēmumi šodien', cost: 'MI izmaksas', health: 'Stāvoklis',
  },
  users: n => lv(n, 'lietotājs', 'lietotāji', 'lietotāju'), usersLoading: '… lietotāji',
  settingsOf: company => `${company}: iestatījumi (tikai lasāmi, atbalstam):`, limit: sum => `dispečera apstiprināšanas limits ${sum}`,
  looksAfter: (name, trucks) => `${name}: ${trucks} auto`,

  onServer: 'Uzņēmumi šajā serverī', newCompany: 'Jauns uzņēmums', cantLoad: why => `Neizdevās ielādēt uzņēmumus: ${why}`,
  sampleFleet: 'Parauga autoparks', notActive: 'Nav aktīvs', viewing: 'Jūs skatāties šo', adminOf: username => `${username}, uzņēmuma administrators`,
  resetPassword: 'Atiestatīt paroli', resetOf: name => `Atiestatīt paroli: ${name}`, firstAdmin: 'Izveidot pirmo administratoru', view: 'Skatīt', viewOf: name => `Skatīt: ${name}`,
  newHelp: 'Sākumā tajā nav lietotāju. Pēc tam izveidosiet pirmo administratoru.', create: 'Izveidot uzņēmumu', companyName: 'Uzņēmuma nosaukums', fleet: 'Autoparks',
  ownVehicles: 'Savi transportlīdzekļi (sākumā tukšs)', trySample: 'Parauga autoparks izmēģināšanai',
  firstAdminOf: company => `Pirmais administrators: ${company}`, createAdmin: 'Izveidot administratoru', firstAdminHelp: 'Šis cilvēks pievieno visus pārējos. Jūs saņemsiet pagaidu paroli, ko viņam nodot.',
  name: 'Vārds', username: 'Lietotājvārds', usernameHelp: 'Burti a-z, cipari, punkts, domuzīme vai e-pasta adrese.',
  askReset: name => `Vai atiestatīt paroli: ${name}?`,
  resetHelp: company => `Tikai administratoram, kurš netiek iekšā (${company}). Vecā parole vairs nederēs, un viņš tiks izrakstīts visur.`,
}
