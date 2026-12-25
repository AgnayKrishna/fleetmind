// Latvian: needs a native-speaker check
import type { gtm as EN } from '../en/gtm.ts'
import { lv } from '../lang.ts'

export const gtm: typeof EN = {
  loading: 'Ielādē potenciālos klientus…', title: 'Izmēģinājuma klienti', status: { draft: 'Melnraksts', approved: 'Apstiprināts', sent: 'Nosūtīts', replied: 'Atbildēja' },
  opens: 'Demonstrācijas atvērumi', researching: (done, todo) => `izpēta ${done}/${todo}…`, demoOpens: n => `demonstrāciju atvēra ${lv(n, 'reizi', 'reizes', 'reižu')}`,
  score: 'Atbilstības vērtējums', hide: 'Paslēpt e-pastu', view: 'Skatīt e-pastu', gmail: 'Atvērt Gmail', markSent: 'Atzīmēt: nosūtīts', markReplied: 'Atzīmēt: atbildēja',
  siteRead: 'mājaslapa izlasīta', to: 'Kam', subject: 'Temats', copy: 'Kopēt', approve: 'Apstiprināt', toDraft: 'Atpakaļ uz melnrakstu', website: 'Mājaslapa',
  neverSent: 'Automātiski nekas netiek sūtīts. Nosūtiet pats no Gmail un tad atzīmējiet kā nosūtītu.',
}
