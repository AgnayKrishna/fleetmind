// Russian: needs a native-speaker check
import type { fleet as EN } from '../en/fleet.ts'
import { ru } from '../lang.ts'

export const fleet: typeof EN = {
  title: 'Автопарк', shown: (all, n) => `${ru(all, 'машина', 'машины', 'машин')}, показано ${n}`,
  updated: (source, s) => `${source}, обновлено ${s} с назад`, search: 'Поиск по номеру, водителю или месту', exportCsv: 'Экспорт CSV',
  importFile: 'Импорт из файла', importTitle: 'Настройка компании: импорт машин, водителей и баз из файла CSV или Excel',
  filter: 'Фильтр по статусу', table: 'Машины', noMatch: 'Ничего не найдено. Измените фильтр или поиск.',
  col: {
    id: 'Машина', driver: 'Водитель', status: 'Статус', where: 'Где', next: 'Следующая остановка', load: 'Загрузка', energy: 'Топливо / заряд',
    drive: 'Осталось ехать', note: 'Заметка ИИ',
  },
  type: 'Тип', positionFrom: 'Источник позиции', driveLeftH: 'Осталось ехать, ч',
  at: place => `место: ${place}`, near: place => `рядом: ${place}`, last: where => `последнее ${where}`, freeNow: 'Сейчас свободна',
  showOnMap: id => `Показать на карте: ${id}`, service: state => `Сервис: ${state}`, noPosition: 'Нет позиции',
  loadPct: pct => `Загрузка ${pct}%`, trackerSilent: 'Трекер этого не сообщает',
  setup: 'Настройка компании из файла',
  setupHelp: 'Импортируйте свои базы, машины и водителей из файла CSV или Excel (.xlsx). Сначала вы увидите каждую строку и каждую проблему; ничего не сохраняется, пока вы не нажмёте «Сохранить». Сначала импортируйте базы, затем машины, затем водителей.',
  whatToImport: 'Что импортировать',
  kind: { depots: 'Базы', vehicles: 'Машины', drivers: 'Водители' },
  kindHelp: {
    depots: 'Столбцы: name, lat, lon (key необязателен).',
    vehicles: 'Столбцы: id (номер), type (diesel truck, diesel van, electric truck, electric van), home depot. Необязательные: driver, capacity kg, height m, width m, length m, weight kg, axles, odometer km.',
    drivers: 'Столбцы: name. Необязательные: vehicle (номер), phone, licence.',
  },
  firstRow: 'В первой строке: названия столбцов (на английском).',
  replaceSamples: n => `Заменить машины-примеры (${n}) машинами из этого файла`,
  replaceHelp: 'Машины-примеры исчезнут с карты и из списка. Их заказы вернутся в очередь (груз на борту передаётся там, где стоит машина). Это сохранится и после перезапуска.',
  chooseFile: 'Выберите файл CSV или Excel', chooseAnother: name => `${name} · выбрать другой файл`, reading: 'Читаем…',
  tooBig: 'Файл слишком большой (не более 1000 кБ).',
  savedRows: (added, updated) => `Сохранено: новых ${added}, обновлено ${updated}`, samplesRemoved: n => `убрано примеров: ${n}`,
  issue: (row, column, text) => `Строка ${row}${column ? `, ${column}` : ''}: ${text}`,
  notUsed: columns => `Не используются столбцы: ${columns}`, errors: 'Ошибки', warnings: 'Предупреждения',
  fixThese: 'Исправьте это в файле и выберите его снова. Ничего не сохранено.', checkThese: 'Проверьте это (импорту не мешает)',
  row: 'Строка',
  column: {
    key: 'ключ', name: 'название', lat: 'широта', lon: 'долгота', id: 'номер', type: 'тип', home_depot: 'база', driver: 'водитель', capacity_kg: 'грузоподъёмность, кг',
    vehicle_id: 'машина', phone: 'телефон', licence: 'категория',
  },
  fixToSave: 'Чтобы сохранить, исправьте ошибки',
  save: {
    depots: n => `Сохранить: ${ru(n, 'база', 'базы', 'баз')}`, vehicles: n => `Сохранить: ${ru(n, 'машина', 'машины', 'машин')}`,
    drivers: n => `Сохранить: ${ru(n, 'водитель', 'водителя', 'водителей')}`,
  },
  saveAndRemove: (n, old) => `Сохранить (${n}) и убрать примеры (${old})`,
}
