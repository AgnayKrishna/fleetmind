// Russian: needs a native-speaker check
import type { logs as EN } from '../en/logs.ts'
import { ru } from '../lang.ts'

export const logs: typeof EN = {
  audit: {
    title: 'Журнал действий',
    help: 'Кто и что делал в вашей компании. Изменить запись никто не может. Через год записи удаляются.',
    helpStaff: 'Кто и что делал. Цены и суммы скрыты. Изменить запись никто не может. Через год записи удаляются.',
    company: 'Компания', staffOnly: 'Сотрудники FleetMind',
    person: 'Пользователь', everyone: 'Все', support: 'Поддержка FleetMind', ai: 'Команда ИИ', unknown: 'Неизвестный логин',
    kind: 'Вид', allKinds: 'Всё', from: 'С', to: 'По',
    time: 'Время', who: 'Кто', what: 'Действие', target: 'Объект', details: 'Подробности',
    address: ip => `Сетевой адрес: ${ip}`,
    empty: 'Для этого выбора записей нет.', more: 'Показать ещё',
    csv: 'Скачать CSV', preparing: 'Готовим…',
    cantLoad: why => `Не удалось загрузить журнал: ${why}`, cantDownload: why => `Не удалось скачать файл: ${why}`,
    kinds: {
      login: 'Входы', user: 'Пользователи', company: 'Компании', settings: 'Настройки', money: 'Цены и счета', approval: 'Утверждения и отмены',
      ai: 'Действия ИИ', order: 'Заказы', export: 'Скачивания', import: 'Импорт', tracker: 'GPS-трекеры', telegram: 'Telegram',
    },
    actions: {
      'login.ok': 'Вход', 'login.failed': 'Неудачный вход', 'login.out': 'Выход', 'login.out_everywhere': 'Выход на всех устройствах',
      'user.create': 'Добавлен пользователь', 'user.change': 'Изменён пользователь', 'user.disable': 'Пользователь заблокирован', 'user.enable': 'Пользователь разблокирован',
      'user.temporary_password': 'Задан временный пароль', 'user.own_password': 'Изменён свой пароль', 'user.trucks': 'Изменены назначенные машины',
      'user.delete': 'Водитель удалён навсегда', 'export.company': 'Скачаны все данные компании', 'export.driver': 'Скачаны данные водителя',
      'company.disable': 'Компания заблокирована', 'company.enable': 'Компания разблокирована', 'company.delete': 'Компания удалена навсегда',
      'company.create':'Создана компания', 'company.view': 'Открыта компания', 'settings.change': 'Изменена настройка',
      'money.rates': 'Изменена ставка', 'money.price': 'Задана цена заказа', 'money.invoice': 'Выставлен счёт',
      'approval.approved': 'Утверждено', 'approval.rejected': 'Отклонено', 'approval.undo': 'Отменено действие ИИ', 'approval.redo': 'Возвращено действие ИИ',
      'ai.assign': 'Назначен заказ', 'ai.reroute': 'Изменён маршрут', 'ai.service_trip': 'Машина отправлена на сервис',
      'ai.customer_notice': 'Клиенты предупреждены о задержке', 'ai.action': 'Выполнено без запроса',
      'order.create': 'Создан заказ', 'order.assign': 'Назначен заказ', 'order.loaded': 'Заказ загружен', 'order.delivered': 'Заказ доставлен',
      'order.sample_add': 'Добавлены заказы-примеры', 'order.sample_remove': 'Убраны заказы-примеры',
      'export.invoice': 'Открыт или скачан счёт', 'export.savings': 'Скачан отчёт об экономии', 'export.audit': 'Скачан этот журнал',
      'import.depots': 'Импортированы базы', 'import.vehicles': 'Импортированы машины', 'import.drivers': 'Импортированы водители',
      'import.fuel': 'Импортированы данные топливных карт', 'import.mileage': 'Импортированы показания одометра', 'import.undo': 'Отменён импорт',
      'tracker.connect': 'Подключён аккаунт GPS', 'tracker.match': 'Машины сопоставлены с трекерами', 'tracker.disconnect': 'Отключён аккаунт GPS',
      'tracker.device_add': 'Добавлен трекер', 'tracker.device_remove': 'Убран трекер',
      'telegram.code': 'Создан код Telegram', 'telegram.connect': 'Подключён Telegram', 'telegram.disconnect': 'Отключён Telegram',
    },
  },

  costs: {
    title: 'Расходы на ИИ',
    help: 'Каждый вызов Claude: какая компания, зачем и сколько это стоило. Вопросы и ответы не сохраняются.',
    month: 'Месяц', cantLoad: why => `Не удалось загрузить расходы на ИИ: ${why}`, empty: 'В этом месяце вызовов Claude не было.',
    company: 'Компания', day: 'День', reason: 'Причина', calls: 'Вызовы', failed: 'Непригодные', overLimit: 'Остановлено лимитом', tokens: 'Токены', cost: 'Стоимость',
    what: 'Что случилось', times: 'Раз', total: 'Всего',
    subscription: usd => `Из них ${usd} прошло по собственной подписке FleetMind на Claude: считается по прайсу, отдельно за вызов не оплачивается.`,
    perCompany: 'По компаниям', perDay: 'По дням', perReason: 'Зачем спрашивали Claude', failures: 'Вызовы без пригодного ответа',
    reasons: { breakdown: 'Поломка', urgent_order: 'Срочный заказ', 'order message': 'Сообщение с заказом', chat: 'Чат', 'sales draft': 'Черновик письма клиенту' },
    outcomes: {
      open: 'Ещё выполняется или прерван перезапуском', rejected: 'Ответ не прошёл проверку', refused: 'Claude отказался', timeout: 'Ответ не пришёл вовремя', error: 'Ошибка',
      cap: 'Дневной лимит исчерпан',
    },
    today: (spent, cap) => `Потрачено сегодня: ${spent} из ${cap}`,
    todayOff: spent => `Потрачено сегодня: ${spent}. Claude для вашей компании выключен.`,
    todayCalls: (n, failed) => `${ru(n, 'вызов', 'вызова', 'вызовов')}${failed ? `, без пригодного ответа: ${failed}` : ''}. В полночь счёт начинается заново.`,
    todayStopped: 'Сегодня лимит исчерпан, поэтому отвечали правила.',
    todayAlsoChat: 'Чат тоже учитывается.',
  },
}
