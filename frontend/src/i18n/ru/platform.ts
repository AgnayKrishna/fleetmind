// Russian: needs a native-speaker check
import type { platform as EN } from '../en/platform.ts'
import { ru } from '../lang.ts'

const calls = (n: number) => ru(n, 'вызов', 'вызова', 'вызовов')

export const platform: typeof EN = {
  health: { ok: 'В порядке', watch: 'Под наблюдением', act: 'Срочно', trial: 'Пробный' },
  plan: { Full: 'Полный', 'On Mapon': 'С Mapon', Trial: 'Пробный', Founding: 'Первые клиенты', Demo: 'Демо' }, phoneApp: 'Приложение в телефоне',
  noKey: 'Ключ не задан', ready: 'Готов, маршрутов ещё нет', standby: 'В резерве', okFailed: (ok, failed) => `успешно ${ok}, с ошибкой ${failed}`,
  totals: 'Итоги платформы',
  tile: {
    companies: 'Компании', vehicles: 'Подключено машин', revenue: 'Выручка за месяц', aiCost: 'Расходы на ИИ с запуска', decisions: 'Решения ИИ сегодня', uptime: 'Доступность, 30 дней',
  },
  plusSamples: n => `и ${ru(n, 'строка-пример', 'строки-примера', 'строк-примеров')} ниже`, brokenNow: n => `сейчас сломано: ${n}`, silent: n => `без сигнала: ${n}`,
  reporting: 'все на связи', simulated: 'симуляция', vsLastMonth: sum => `${sum} к прошлому месяцу`,
  apiCalls: n => `Claude API: ${calls(n)}`, rulesFree: 'режим правил, без расходов на API', claudeCode: 'режим Claude Code',
  undone: n => `отменено пользователями: ${n}`, incidents: n => ru(n, 'инцидент', 'инцидента', 'инцидентов'),
  integrations: 'Интеграции',
  service: { tomtom: 'Маршруты TomTom', here: 'HERE (резерв)', osrm: 'OSRM (простые дороги)', weather: 'Погода Open-Meteo', claude: 'Claude', telegram: 'Бот Telegram' },
  weatherDefault: 'Не отвечает, берём значение по умолчанию', weatherOk: text => `Работает, ${text}`, claudeOff: 'Выключен, работают только правила',
  claudeErrors: n => `Ошибки: ${n}`, claudeOk: n => `Работает, ${calls(n)}`, notConnected: 'Ещё не подключён',
  attention: 'Требует внимания',
  aiDown: company => `${company}: команда ИИ не отвечает`, rulesRun: why => `${why}. Правила продолжают работать.`,
  basicRoutes: n => `Маршруты, посчитанные по прямой: ${n}`, basicRoutesHelp: 'Ни один сервис маршрутов по ним не ответил. Водителям нужно проверить высоту мостов.',
  waiting: (n, company) => `${company}: ${ru(n, 'решение ждёт', 'решения ждут', 'решений ждут')}`, waitingHelp: admin => `Решает ${admin} или диспетчеры. Вы можете смотреть, но не решать.`,
  undoRate: (company, pct) => `${company}: отменено ${pct}% решений`, undoRateHelp: 'Обычно меньше 6%. Возможно, диспетчеру нужны другие лимиты.',
  trialEnds: (company, days) => `${company}: пробный период закончится через ${ru(days, 'день', 'дня', 'дней')}`, trialHelp: (decisions, undone) => `Решений в день: ${decisions}, отменено: ${undone}. Удачный момент позвонить.`,
  customers: 'Компании-клиенты', companies: 'Компании', filter: 'Фильтр компаний', filters: { all: 'Все', ok: 'В порядке', watch: 'Стоит проверить', trial: 'Пробные' },
  col: {
    company: 'Компания', plan: 'Тариф', vehicles: 'Машины', monthly: 'В месяц', tracker: 'Данные GPS', decisions: 'Решения ИИ сегодня', cost: 'Расходы на ИИ', health: 'Состояние',
  },
  users: n => ru(n, 'пользователь', 'пользователя', 'пользователей'), usersLoading: '… пользователи',
  settingsOf: company => `${company}: настройки (только чтение, для поддержки):`, limit: sum => `лимит утверждения диспетчера ${sum}`,
  looksAfter: (name, trucks) => `${name}: ${ru(trucks, 'машина', 'машины', 'машин')}`,

  onServer: 'Компании на этом сервере', newCompany: 'Новая компания', cantLoad: why => `Не удалось загрузить компании: ${why}`,
  sampleFleet: 'Автопарк-пример', notActive: 'Не активна', viewing: 'Вы смотрите эту', adminOf: username => `${username}, администратор компании`,
  resetPassword: 'Сбросить пароль', resetOf: name => `Сбросить пароль: ${name}`, firstAdmin: 'Создать первого администратора', view: 'Смотреть', viewOf: name => `Смотреть: ${name}`,
  newHelp: 'Сначала в ней нет пользователей. Затем вы создадите первого администратора.', create: 'Создать компанию', companyName: 'Название компании', fleet: 'Автопарк',
  ownVehicles: 'Свои машины (сначала пусто)', trySample: 'Автопарк-пример, чтобы попробовать',
  firstAdminOf: company => `Первый администратор: ${company}`, createAdmin: 'Создать администратора', firstAdminHelp: 'Этот человек добавит всех остальных. Вы получите для него временный пароль.',
  name: 'Имя', username: 'Логин', usernameHelp: 'Буквы a-z, цифры, точка, дефис или адрес эл. почты.',
  askReset: name => `Сбросить пароль: ${name}?`,
  resetHelp: company => `Только для администратора, который не может войти (${company}). Старый пароль перестанет работать, и он выйдет на всех устройствах.`,
}
