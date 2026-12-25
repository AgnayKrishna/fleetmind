// Latvian: needs a native-speaker check
import type { setup as EN } from '../en/setup.ts'
import { lv } from '../lang.ts'

export const setup: typeof EN = {
  title: 'Uzņēmuma iestatīšana', intro: 'Septiņi īsi soļi. Viss ievadītais tiek uzreiz saglabāts, tāpēc varat apstāties un turpināt vēlāk.',
  steps: { company: 'Uzņēmuma rekvizīti', depots: 'Bāzes', vehicles: 'Transportlīdzekļi', drivers: 'Vadītāji', users: 'Lietotāji', tracker: 'GPS ierīces', done: 'Gatavs' },
  help: {
    company: 'Tie tiek drukāti rēķinos. Bez tiem var plānot reisus, bet nevar izrakstīt rēķinus.',
    depots: 'Kur jūsu auto sāk un beidz dienu. Vajag vismaz vienu.',
    vehicles: 'Katrs kravas auto un furgons ar numurzīmi un bāzi. Vajag vismaz vienu.',
    drivers: 'Katra auto vadītājs ar tālruņa numuru birojam.',
    users: 'Kas var pieslēgties: dispečeri birojā un vadītāji savā telefonā.',
    tracker: 'Auto parādās kartē, kad GPS ierīce nosūta to pozīciju.',
  },
  stepOf: (n, all) => `${n}. solis no ${all}`, isDone: 'izdarīts', isSkipped: 'izlaists', isNeeded: 'obligāts',
  next: 'Tālāk', saveNext: 'Saglabāt un turpināt', skip: 'Pagaidām izlaist', later: 'Turpināt vēlāk', needed: 'Šo soli nevar izlaist: bez tā nevar ieplānot nevienu pasūtījumu.',
  missingDetails: what => `Vēl nav aizpildīts: ${what}`,
  cantLoad: why => `Neizdevās ielādēt iestatīšanu: ${why}`,

  addDepot: 'Pievienot bāzi', addVehicle: 'Pievienot auto', addDriver: 'Pievienot vadītāju', fromFile: 'Importēt no faila', add: 'Pievienot',
  noDepots: 'Bāzu vēl nav.', noVehicles: 'Transportlīdzekļu vēl nav.', noDrivers: 'Vadītāju vēl nav.', depotFirst: 'Vispirms pievienojiet bāzi: tā vajadzīga katram auto.',
  depotName: 'Nosaukums', depotNameHint: 'Piemēram, Galvenā bāze', lat: 'Ģeogrāfiskais platums', lon: 'Ģeogrāfiskais garums',
  depotHelp: 'Noklikšķiniet vietu kartē vai ierakstiet koordinātas.', map: 'Karte: noklikšķiniet, kur atrodas bāze',
  plate: 'Numurzīme', plateHint: 'Piemēram, AB-1234', type: 'Veids', home: 'Bāze', capacity: 'Celtspēja, kg', usual: 'Tukšs = šim veidam parastais izmērs',
  size: 'Izmēri un svars kravas auto maršrutiem', height: 'Augstums, m', width: 'Platums, m', length: 'Garums, m', weight: 'Pilna masa, kg', axles: 'Asis', odometer: 'Odometrs, km',
  vehicleHelp: 'To visu vēlāk var mainīt, importējot failu ar to pašu numurzīmi.',
  driverName: 'Vārds, uzvārds', vehicle: 'Auto', noVehicle: 'Auto vēl nav', phone: 'Tālrunis', licence: 'Vadītāja apliecības kategorijas', driverHelp: 'Lai vadītājs varētu pieslēgties telefonā, nākamajā solī pievienojiet lietotāju.',
  added: name => `Pievienots: ${name}`, removed: name => `Noņemts: ${name}`, removeOf: name => `Noņemt: ${name}`,
  askRemove: name => `Vai noņemt: ${name}?`, removeHelp: 'Jebkurā brīdī varat pievienot no jauna.', noDriver: 'nav vadītāja',

  readyTitle: 'Jūsu uzņēmums ir gatavs darbam', readyText: 'Tagad varat izveidot pirmo pasūtījumu. FleetMind plāno tikai ar jūsu auto; parauga datu šeit nav.',
  notReady: 'Vēl nav gatavs', stillNeeds: 'Bez šī diena nevar sākties:', openLater: 'Atstāts vēlākam. To atradīsiet iestatījumos:',
  noTracker: 'GPS ierīce vēl nav pieslēgta, tāpēc līdz tam pie auto būs “Vēl nav pozīcijas”.',
  finish: 'Pabeigt un atvērt karti', toMap: 'Atvērt karti', finished: 'Iestatīšana pabeigta',

  banner: 'Uzņēmuma iestatīšana nav pabeigta.', go: 'Turpināt iestatīšanu',
  waitingTitle: 'Šis uzņēmums vēl tiek iestatīts', waiting: admin => `${admin} vēl pievieno jūsu auto. Kad tas būs izdarīts, šeit parādīsies karte un pasūtījumi.`,
  waitingAnyone: 'Uzņēmuma administrators vēl pievieno auto. Kad tas būs izdarīts, šeit parādīsies karte un pasūtījumi.',
  emptyTitle: 'Jūsu karte vēl ir tukša', emptyText: 'Pievienojiet bāzi un pirmo auto, un diena var sākties.',

  again: 'Uzņēmuma iestatīšana', againHelp: 'Vēlreiz iziet soļus: rekvizīti, bāzes, transportlīdzekļi, vadītāji, lietotāji un GPS ierīces.', open: 'Atvērt iestatīšanu',

  undoTitle: 'Atgriezt parauga autoparku', undoUntil: until => `Iespējams līdz ${until} vai līdz pirmajam pasūtījumam.`,
  undo: 'Atsaukt aizstāšanu', askUndo: 'Vai atgriezt parauga autoparku?',
  undoHelp: (back, leave) => `Atgriezīsies ${lv(back, 'parauga transportlīdzeklis', 'parauga transportlīdzekļi', 'parauga transportlīdzekļu')}.${leave ? ` No autoparka pazudīs: ${leave}.` : ''}`,
  undone: n => `Atgriezti parauga transportlīdzekļi: ${n}`,
}
