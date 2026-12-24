// Latvian: needs a native-speaker check
import type { password as EN } from '../en/password.ts'

export const password: typeof EN = {
  title: 'Mainīt paroli', forcedTitle: 'Izvēlieties savu paroli',
  forcedHelp: 'Jūs pieslēdzāties ar pagaidu paroli. Lai turpinātu, izvēlieties savu.',
  help: 'Šeit jūs paliksiet pieslēgts. Visās citās ierīcēs notiks izrakstīšanās.',
  current: 'Pašreizējā parole', temporary: 'Pagaidu parole', next: 'Jaunā parole', repeat: 'Jaunā parole vēlreiz',
  rules: 'Vismaz 10 rakstzīmes', save: 'Saglabāt paroli', cancel: 'Atcelt', signOut: 'Iziet', done: 'Parole nomainīta',
  short: 'Vajag vismaz 10 rakstzīmes.', same: 'Jaunajai parolei jāatšķiras no vecās.',
  username: 'Parole nedrīkst būt jūsu lietotājvārds.', mismatch: 'Abas jaunās paroles nesakrīt.',
  wrong: 'Pašreizējā parole nav pareiza.', tooMany: 'Pārāk daudz nepareizu mēģinājumu. Pagaidiet 5 minūtes un mēģiniet vēlreiz.',
  offline: 'Nav savienojuma. Parole nav nomainīta. Mēģiniet vēlreiz.',
}
