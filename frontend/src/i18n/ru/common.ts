// Russian: needs a native-speaker check
import type { common as EN } from '../en/common.ts'
import { ru } from '../lang.ts'

export const common: typeof EN = {
  close: 'Закрыть', cancel: 'Отмена', send: 'Отправить', done: 'Готово', save: 'Сохранить', copied: 'Скопировано', loading: 'Загрузка…',
  tryAgain: 'Попробовать ещё раз', show: 'Показать', saving: 'Сохраняем…', undo: 'Отменить', back: 'Назад', choose: 'Выберите…', all: 'Все', none: 'нет',
  remove: 'Убрать', edit: 'Изменить', yes: 'да', no: 'нет', retry: 'Повторить',
  language: 'Язык',
  sampleData: 'Пример данных', sampleTitle: 'Вымышленные станции и цены, пока не подключены настоящие данные',
  you: 'Вы', people: 'Люди', exclVat: 'без НДС',
  h: 'ч', min: 'мин', km: 'км', kg: 'кг',
  noConnection: 'Нет связи. Попробуйте ещё раз.', cantReach: 'Нет связи с сервером.',
  updating: 'Сервер обновляется', error: status => `Ошибка ${status}`,
  demoKey: 'В этой демоверсии изменения закрыты. Пароль демоверсии:',

  status: { route: 'В пути', loading: 'Загрузка', parked: 'Стоит', risk: 'Риск опоздания', act: 'Срочно', nosignal: 'Нет сигнала' },
  noPosition: 'Позиции ещё нет', noSignalSince: at => `Нет сигнала с ${at}`,
  liveGps: 'GPS онлайн', simulation: 'Симуляция',
  doing: {
    to_pickup: 'Едет на загрузку', to_dropoff: 'Доставляет', to_depot: 'Едет на базу', to_fuel: 'Едет на заправку или зарядку',
    routing: 'Строит маршрут', loading: 'Загружается', unloading: 'Разгружается', idle: 'Свободен', break: 'Перерыв водителя',
    refuel: 'Заправляется или заряжается', broken: 'Сломан', service: 'На сервисе',
  },
  nightRest: 'Ночной отдых (11 ч)',
  type: { truck_diesel: 'Дизельный грузовик', van_diesel: 'Дизельный фургон', truck_ev: 'Электрогрузовик', van_ev: 'Электрофургон' },
  team: {
    Orchestrator: 'Руководитель', 'Dispatch Agent': 'Диспетчер', 'Maintenance Agent': 'Техобслуживание', 'Route Agent': 'Маршруты',
    'Fuel & Cost Agent': 'Топливо и расходы', 'GTM Agent': 'Поиск клиентов',
  },
  role: { superadmin: 'Суперадминистратор', logistics_admin: 'Администратор компании', employee: 'Диспетчер', driver: 'Водитель', guest: 'Гость' },
  rates: {
    pricing_diesel_eur_l: 'Дизель, € за литр', pricing_electricity_eur_kwh: 'Электричество, € за кВт·ч',
    pricing_driver_eur_h: 'Водитель, € в час', pricing_toll_truck_eur_km: 'Дорожные сборы, грузовики, € за км',
    pricing_toll_van_eur_km: 'Дорожные сборы, фургоны, € за км', pricing_margin_pct: 'Желаемая маржа, %',
  },
  order: { pending: 'Ожидает', assigned: 'Назначен', loading: 'Загрузка', in_transit: 'В пути', delivered: 'Доставлен' },
  kind: { assign: 'Назначение заказов', reroute: 'Смена маршрута', service_trip: 'Поездки на сервис', customer_notice: 'Сообщения клиентам' },
  serviceStatus: { overdue: 'просрочено', 'due soon': 'скоро срок', unknown: 'неизвестно', ok: 'в порядке' },
  vehicles: n => ru(n, 'машина', 'машины', 'машин'), orders: n => ru(n, 'заказ', 'заказа', 'заказов'),
  days: n => ru(n, 'день', 'дня', 'дней'),
  minLate: n => `опоздание ${n} мин`, onTime: 'вовремя',
}
