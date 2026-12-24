// Driver page strings in Latvian, Russian and English (design: language switch LV / RU / EN).
import { PASSWORD_TEXT } from '@/components/ChangePassword'

export type Lang = 'lv' | 'ru' | 'en'
export const LANGS: Lang[] = ['lv', 'ru', 'en']

const EN = {
  today: 'Today', drivingLeft: 'driving left', breakDueIn: 'Break due in', breakNow: 'Take your break now',
  onBreak: 'On a break', now: 'Now', noJob: 'No job right now', noJobBody: 'Dispatch will send you one. Stay where you are.',
  arriveBy: 'Arrive by', then: 'then', navigate: 'Navigate', arrived: "I've arrived", loaded: 'Loaded, leave now',
  handOver: 'Hand over the load', later: 'Later today', backToDepot: 'Back to depot', deliverTo: 'Deliver to',
  pickUpAt: 'Pick up at', photosSignature: 'Photos and signature needed', fuelStop: 'Fuel or charge stop planned',
  report: 'Report a problem', reported: 'Problem reported, help is on the way', startBreak: 'Start break',
  whatsWrong: "What's wrong? (optional)", send: 'Send', cancel: 'Cancel', fromDispatch: 'From dispatch',
  photoSent: 'Photo sent', photoWaiting: 'Photo waits for signal', photoFailed: 'Photo not sent',
  photoRetry: 'Try again', photosKept: 'Photos not sent yet. They stay on this phone and are sent again automatically.',
  photoLost: 'The phone is full. A photo was not kept.',
  photos: '1. Photos of the load', addPhoto: 'Add photo', receiver: '2. Who received it', receiverPh: 'Name of the receiver',
  signature: '3. Signature', signHere: 'Sign here', clear: 'Clear', damaged: 'Something is damaged or missing',
  damagedPh: 'What is damaged or missing?', delivered: 'Delivered', worksOffline: 'Works offline. Sends when you have signal.',
  back: 'Back', needSign: 'Add the receiver’s name and signature first.', sent: 'Sent. Dispatch has been told.',
  savedOffline: 'Saved on the phone. It sends when you have signal.', waiting: 'waiting to send', urgent: 'Urgent',
  hazmat: 'Dangerous goods (ADR)', kmLeft: 'km left', late: 'min late', onTime: 'on time', fuel: 'Fuel', battery: 'Battery',
  notDriver: 'This page is for drivers. Open the dashboard instead.', openDashboard: 'Open the dashboard', signOut: 'Sign out',
  signOutAll: 'Log out on all devices', signOutAllFailed: 'No signal. You are still logged in. Try again.',
  signOutAllAsk: 'Log out on every phone and computer, including this one? You will need your password to sign in again.',
  offline: 'No signal. Showing the last known job.', loading: 'Loading your day…', hoursUnit: 'h', minUnit: 'min',
  simulation: 'Simulation', liveGps: 'Live GPS', noSignalSince: 'No GPS signal since', noPosition: 'No GPS position yet',
  atStop: 'Looks like you are there. Tap "I\'ve arrived".',
  // driving-time co-pilot (EU 561/2006); {t} is a time like "1 h 05"
  thisWeek: 'This week', left: 'left', dailyRestIn: 'Daily rest in', weeklyRestIn: 'Weekly rest in',
  weeklyRestBy: 'Weekly rest by', extendedDay: '10 h day',
  hw: {
    break_soon: 'Break due in {t} of driving', break_now: 'Stop for your break now', break_over: 'Over 4 h 30 without a break. Stop now.',
    day_extend: '9 h reached. You may drive up to 10 h today, otherwise rest now.',
    day_soon: 'Only {t} of driving left today', day_now: 'No driving left today. Daily rest now.', day_over: 'Over today’s driving limit. Stop now.',
    week_soon: 'Only {t} of driving left this week', week_now: 'No driving left this week', week_over: 'Over the 56 h weekly limit. Stop now.',
    fortnight_soon: 'Only {t} left in the 2-week limit (90 h)', fortnight_now: '2-week limit (90 h) reached', fortnight_over: 'Over the 2-week limit (90 h). Stop now.',
    rest_soon: 'Start your daily rest within {t}', rest_over: 'Your daily rest is overdue',
    weekly_rest_soon: 'Weekly rest due within {t}', weekly_rest_over: 'Your weekly rest is overdue',
  } as Record<string, string>,
  tg: {                       // connect Telegram (TelegramCard.tsx); {n} is minutes. TODO native speaker: check LV and RU
    help: 'Do your job from Telegram: get a code here and send it to the FleetMind bot.', get: 'Get a code',
    send: 'Send this to the FleetMind bot in Telegram within {n} minutes. It works once. Don’t show it to anyone.', open: 'Open Telegram',
    connected: 'Your account is connected to Telegram.', disconnect: 'Disconnect', off: 'Telegram is off for your company.',
    failed: 'No signal. Try again.',
  },
  pw: PASSWORD_TEXT,          // change password (components/ChangePassword.tsx)
}
type Strings = typeof EN

const LV: Strings = {
  today: 'Šodien', drivingLeft: 'braukšanas atlicis', breakDueIn: 'Pārtraukums pēc', breakNow: 'Laiks pārtraukumam',
  onBreak: 'Pārtraukumā', now: 'Tagad', noJob: 'Šobrīd nav darba', noJobBody: 'Dispečers drīz atsūtīs jaunu. Paliec, kur esi.',
  arriveBy: 'Ierasties līdz', then: 'pēc tam', navigate: 'Navigācija', arrived: 'Esmu ieradies', loaded: 'Iekrauts, braucu',
  handOver: 'Nodot kravu', later: 'Vēlāk šodien', backToDepot: 'Atpakaļ uz bāzi', deliverTo: 'Piegādāt uz',
  pickUpAt: 'Iekraut', photosSignature: 'Vajag foto un parakstu', fuelStop: 'Plānota uzpilde vai uzlāde',
  report: 'Ziņot par problēmu', reported: 'Problēma paziņota, palīdzība ceļā', startBreak: 'Sākt pārtraukumu',
  whatsWrong: 'Kas noticis? (nav obligāti)', send: 'Sūtīt', cancel: 'Atcelt', fromDispatch: 'No dispečera',
  photoSent: 'Foto nosūtīts', photoWaiting: 'Foto gaida signālu', photoFailed: 'Foto nav nosūtīts',
  photoRetry: 'Vēlreiz', photosKept: 'Foto vēl nav nosūtīti. Tie paliek šajā telefonā un tiks nosūtīti automātiski.',
  photoLost: 'Telefona atmiņa ir pilna. Foto netika saglabāts.',
  photos: '1. Kravas foto', addPhoto: 'Pievienot foto', receiver: '2. Kas saņēma', receiverPh: 'Saņēmēja vārds',
  signature: '3. Paraksts', signHere: 'Parakstieties šeit', clear: 'Notīrīt', damaged: 'Kaut kas ir bojāts vai trūkst',
  damagedPh: 'Kas ir bojāts vai trūkst?', delivered: 'Piegādāts', worksOffline: 'Darbojas bez interneta. Nosūtīs, kad būs signāls.',
  back: 'Atpakaļ', needSign: 'Vispirms ieraksti saņēmēja vārdu un parakstu.', sent: 'Nosūtīts. Dispečers zina.',
  savedOffline: 'Saglabāts telefonā. Nosūtīs, kad būs signāls.', waiting: 'gaida nosūtīšanu', urgent: 'Steidzami',
  hazmat: 'Bīstamā krava (ADR)', kmLeft: 'km atlikuši', late: 'min kavējas', onTime: 'laikā', fuel: 'Degviela', battery: 'Akumulators',
  notDriver: 'Šī lapa ir vadītājiem. Atver vadības paneli.', openDashboard: 'Atvērt paneli', signOut: 'Iziet',
  signOutAll: 'Iziet visās ierīcēs', signOutAllFailed: 'Nav signāla. Tu vēl neesi izgājis. Mēģini vēlreiz.',
  signOutAllAsk: 'Iziet visos telefonos un datoros, arī šajā? Lai pieslēgtos no jauna, vajadzēs paroli.',
  offline: 'Nav signāla. Rāda pēdējo zināmo darbu.', loading: 'Ielādē tavu dienu…', hoursUnit: 'h', minUnit: 'min',
  simulation: 'Simulācija', liveGps: 'GPS tiešraidē', noSignalSince: 'Nav GPS signāla kopš', noPosition: 'Vēl nav GPS pozīcijas',
  atStop: 'Izskatās, ka esi klāt. Nospied "Esmu ieradies".',
  thisWeek: 'Šonedēļ', left: 'atlicis', dailyRestIn: 'Diennakts atpūta pēc', weeklyRestIn: 'Nedēļas atpūta pēc',
  weeklyRestBy: 'Nedēļas atpūta līdz', extendedDay: '10 h diena',
  hw: {
    break_soon: 'Pārtraukums pēc {t} braukšanas', break_now: 'Apstājies pārtraukumam tagad', break_over: 'Vairāk nekā 4 h 30 bez pārtraukuma. Apstājies.',
    day_extend: 'Sasniegtas 9 h. Šodien drīkst braukt līdz 10 h, citādi atpūta tagad.',
    day_soon: 'Šodien atlicis tikai {t} braukšanas', day_now: 'Šodien braukšanas laiks beidzies. Diennakts atpūta.', day_over: 'Pārsniegts dienas braukšanas laiks. Apstājies.',
    week_soon: 'Šonedēļ atlicis tikai {t} braukšanas', week_now: 'Šonedēļ braukšanas laiks beidzies', week_over: 'Pārsniegts 56 h nedēļas limits. Apstājies.',
    fortnight_soon: 'Divu nedēļu limitā (90 h) atlicis tikai {t}', fortnight_now: 'Sasniegts divu nedēļu limits (90 h)', fortnight_over: 'Pārsniegts divu nedēļu limits (90 h). Apstājies.',
    rest_soon: 'Sāc diennakts atpūtu {t} laikā', rest_over: 'Diennakts atpūta nokavēta',
    weekly_rest_soon: 'Nedēļas atpūta jāsāk {t} laikā', weekly_rest_over: 'Nedēļas atpūta nokavēta',
  },
  tg: {
    help: 'Strādā no Telegram: saņem šeit kodu un nosūti to FleetMind botam.', get: 'Saņemt kodu',
    send: 'Nosūti šo FleetMind botam Telegram {n} minūšu laikā. Kods der vienu reizi. Nerādi to nevienam.', open: 'Atvērt Telegram',
    connected: 'Tavs konts ir savienots ar Telegram.', disconnect: 'Atvienot', off: 'Tavā uzņēmumā Telegram ir izslēgts.',
    failed: 'Nav signāla. Mēģini vēlreiz.',
  },
  pw: {
    title: 'Mainīt paroli', forcedTitle: 'Izvēlies savu paroli',
    forcedHelp: 'Tu pieslēdzies ar pagaidu paroli. Lai turpinātu, izvēlies savu.',
    help: 'Šeit tu paliksi pieslēgts. Visās citās ierīcēs notiks izrakstīšanās.',
    current: 'Pašreizējā parole', temporary: 'Pagaidu parole', next: 'Jaunā parole', repeat: 'Jaunā parole vēlreiz',
    rules: 'Vismaz 10 rakstzīmes', save: 'Saglabāt paroli', cancel: 'Atcelt', signOut: 'Iziet', done: 'Parole nomainīta',
    short: 'Vajag vismaz 10 rakstzīmes.', same: 'Jaunajai parolei jāatšķiras no vecās.',
    username: 'Parole nedrīkst būt tavs lietotājvārds.', mismatch: 'Abas jaunās paroles nesakrīt.',
    wrong: 'Pašreizējā parole nav pareiza.', tooMany: 'Pārāk daudz nepareizu mēģinājumu. Pagaidi 5 minūtes un mēģini vēlreiz.',
    offline: 'Nav savienojuma. Parole nav nomainīta. Mēģini vēlreiz.',
  },
}

const RU: Strings = {
  today: 'Сегодня', drivingLeft: 'вождения осталось', breakDueIn: 'Перерыв через', breakNow: 'Пора сделать перерыв',
  onBreak: 'На перерыве', now: 'Сейчас', noJob: 'Сейчас нет заказа', noJobBody: 'Диспетчер скоро пришлёт новый. Оставайтесь на месте.',
  arriveBy: 'Прибыть до', then: 'затем', navigate: 'Навигация', arrived: 'Я на месте', loaded: 'Загружено, еду',
  handOver: 'Сдать груз', later: 'Позже сегодня', backToDepot: 'Назад на базу', deliverTo: 'Доставить в',
  pickUpAt: 'Забрать в', photosSignature: 'Нужны фото и подпись', fuelStop: 'Запланирована заправка или зарядка',
  report: 'Сообщить о проблеме', reported: 'Проблема отправлена, помощь в пути', startBreak: 'Начать перерыв',
  whatsWrong: 'Что случилось? (необязательно)', send: 'Отправить', cancel: 'Отмена', fromDispatch: 'От диспетчера',
  photoSent: 'Фото отправлено', photoWaiting: 'Фото ждёт сигнала', photoFailed: 'Фото не отправлено',
  photoRetry: 'Повторить', photosKept: 'Фото ещё не отправлены. Они остаются в этом телефоне и отправятся автоматически.',
  photoLost: 'Память телефона заполнена. Фото не сохранено.',
  photos: '1. Фото груза', addPhoto: 'Добавить фото', receiver: '2. Кто принял', receiverPh: 'Имя получателя',
  signature: '3. Подпись', signHere: 'Подпишите здесь', clear: 'Стереть', damaged: 'Что-то повреждено или отсутствует',
  damagedPh: 'Что повреждено или отсутствует?', delivered: 'Доставлено', worksOffline: 'Работает без сети. Отправит, когда появится связь.',
  back: 'Назад', needSign: 'Сначала имя получателя и подпись.', sent: 'Отправлено. Диспетчер в курсе.',
  savedOffline: 'Сохранено в телефоне. Отправится, когда появится связь.', waiting: 'ждут отправки', urgent: 'Срочно',
  hazmat: 'Опасный груз (ADR)', kmLeft: 'км осталось', late: 'мин опоздание', onTime: 'вовремя', fuel: 'Топливо', battery: 'Батарея',
  notDriver: 'Эта страница для водителей. Откройте панель управления.', openDashboard: 'Открыть панель', signOut: 'Выйти',
  signOutAll: 'Выйти на всех устройствах', signOutAllFailed: 'Нет связи. Выход не выполнен. Попробуйте ещё раз.',
  signOutAllAsk: 'Выйти на всех телефонах и компьютерах, включая этот? Чтобы войти снова, понадобится пароль.',
  offline: 'Нет связи. Показан последний известный заказ.', loading: 'Загружаем ваш день…', hoursUnit: 'ч', minUnit: 'мин',
  simulation: 'Симуляция', liveGps: 'GPS в реальном времени', noSignalSince: 'Нет сигнала GPS с', noPosition: 'Позиции GPS ещё нет',
  atStop: 'Похоже, вы на месте. Нажмите «Я на месте».',
  thisWeek: 'На этой неделе', left: 'осталось', dailyRestIn: 'Ежедневный отдых через', weeklyRestIn: 'Еженедельный отдых через',
  weeklyRestBy: 'Еженедельный отдых до', extendedDay: 'день 10 ч',
  hw: {
    break_soon: 'Перерыв через {t} вождения', break_now: 'Остановитесь на перерыв сейчас', break_over: 'Больше 4 ч 30 без перерыва. Остановитесь.',
    day_extend: 'Достигнуто 9 ч. Сегодня можно до 10 ч, иначе отдых сейчас.',
    day_soon: 'Сегодня осталось всего {t} вождения', day_now: 'На сегодня вождение закончено. Ежедневный отдых.', day_over: 'Превышено дневное время вождения. Остановитесь.',
    week_soon: 'На этой неделе осталось всего {t} вождения', week_now: 'На этой неделе вождение закончено', week_over: 'Превышен недельный лимит 56 ч. Остановитесь.',
    fortnight_soon: 'В двухнедельном лимите (90 ч) осталось всего {t}', fortnight_now: 'Достигнут двухнедельный лимит (90 ч)', fortnight_over: 'Превышен двухнедельный лимит (90 ч). Остановитесь.',
    rest_soon: 'Начните ежедневный отдых в течение {t}', rest_over: 'Ежедневный отдых просрочен',
    weekly_rest_soon: 'Еженедельный отдых нужен в течение {t}', weekly_rest_over: 'Еженедельный отдых просрочен',
  },
  tg: {
    help: 'Работайте через Telegram: получите здесь код и отправьте его боту FleetMind.', get: 'Получить код',
    send: 'Отправьте это боту FleetMind в Telegram в течение {n} минут. Код действует один раз. Никому его не показывайте.', open: 'Открыть Telegram',
    connected: 'Ваш аккаунт подключён к Telegram.', disconnect: 'Отключить', off: 'В вашей компании Telegram выключен.',
    failed: 'Нет связи. Попробуйте ещё раз.',
  },
  pw: {
    title: 'Сменить пароль', forcedTitle: 'Придумайте свой пароль',
    forcedHelp: 'Вы вошли с временным паролем. Чтобы продолжить, придумайте свой.',
    help: 'Здесь вы останетесь в системе. На всех других устройствах будет выполнен выход.',
    current: 'Текущий пароль', temporary: 'Временный пароль', next: 'Новый пароль', repeat: 'Новый пароль ещё раз',
    rules: 'Не менее 10 символов', save: 'Сохранить пароль', cancel: 'Отмена', signOut: 'Выйти', done: 'Пароль изменён',
    short: 'Нужно не менее 10 символов.', same: 'Новый пароль должен отличаться от старого.',
    username: 'Пароль не может совпадать с именем пользователя.', mismatch: 'Новые пароли не совпадают.',
    wrong: 'Текущий пароль неверный.', tooMany: 'Слишком много неверных попыток. Подождите 5 минут и попробуйте снова.',
    offline: 'Нет связи. Пароль не изменён. Попробуйте ещё раз.',
  },
}

export const STRINGS: Record<Lang, Strings> = { en: EN, lv: LV, ru: RU }
export const LOCALE: Record<Lang, string> = { en: 'en-GB', lv: 'lv-LV', ru: 'ru-RU' }

export function savedLang(): Lang {
  try {
    const l = localStorage.getItem('fmLang')
    if (l === 'lv' || l === 'ru' || l === 'en') return l
  } catch { /* storage blocked */ }
  const nav = (navigator.language || '').slice(0, 2)
  return nav === 'lv' || nav === 'ru' ? nav : 'en'
}
