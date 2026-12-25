// Russian: needs a native-speaker check
import type { system as EN } from '../en/system.ts'
import { ru } from '../lang.ts'

export const system: typeof EN = {
  title: 'Состояние системы', refresh: 'Обновить', cantLoad: why => `Не удалось загрузить состояние системы: ${why}`,
  updated: at => `Обновлено ${at}`, never: 'никогда', unknown: 'Сейчас неизвестно', off: 'Выключено', on: 'Включено', none: 'Нет',
  ofMost: (used, most) => `${used} из ${most}`,
  database: 'База данных', answers: ms => `Отвечает, ${ms} мс`, noAnswer: 'Не отвечает',
  schema: (version, newest) => `Версия схемы: ${version}, новейшая: ${newest}`,
  photos: 'Хранилище фото', bucket: 'Закрытое хранилище', disk: 'Диск этого сервера', notSetUp: 'Настроено неверно', diskHint: 'При замене сервера фото могут пропасть.',
  backup: 'Резервная копия', lastBackup: at => `Последняя удачная копия: ${at}`, lastFailure: (at, why) => `Последний сбой: ${at}, ${why}`,
  rows: (_, shown) => `строк: ${shown}`, backupOff: 'Ежедневное резервное копирование выключено',
  server: 'Сервер', uptime: time => `Работает ${time}`, memory: used => `Память: ${used}`, d: 'д.',
  services: 'Внешние сервисы', servicesHint: 'По последним настоящим запросам с момента запуска. Открытие этой страницы ничего у них не запрашивает.',
  service: 'Сервис', state: 'Состояние', today: 'Запросов сегодня', lastOk: 'Последний успех', lastError: 'Последняя ошибка',
  companies: 'Компании', company: 'Компания', trackers: 'GPS-трекеры', telegram: 'Telegram', lastSeen: at => `последний сигнал: ${at}`,
  sample: 'автопарк-пример', noTrackers: 'Не подключены', teltonika: n => `Teltonika, ${ru(n, 'устройство', 'устройства', 'устройств')}`,
  errors: 'Ошибки с момента запуска', noErrors: 'Ошибок нет.', time: 'Время', what: 'Что', where: 'Где', request: 'Номер запроса', other: 'Другая',
  serviceNames: {
    tomtom: 'Маршруты TomTom', tomtom_tiles: 'Карта TomTom', here: 'Маршруты HERE', osrm: 'Маршруты OSRM', weather: 'Погода', claude: 'Claude', telegram: 'Telegram',
  },
  states: {
    on: 'Включено', off: 'Выключено', paused: 'Приостановлено', 'limit reached': 'Лимит исчерпан', running: 'Работает', stopped: 'Не работает', replaced: 'Обновляется',
  },
  mine: {
    title: 'Система', label: 'Состояние системы вашей компании', on: 'включён', off: 'выключен', backup: 'Последняя резервная копия', noBackup: 'ещё нет',
    unknown: 'сейчас неизвестно', notConnected: 'не подключены', seenNever: 'подключены, сигнала ещё не было', sample: 'в автопарке-примере не используются',
  },
}
