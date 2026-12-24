// Russian: needs a native-speaker check
import type { reports as EN } from '../en/reports.ts'

export const reports: typeof EN = {
  tile: {
    delivered: 'доставлено', onTime: 'вовремя', km: 'км пройдено', fuel: 'топливо и зарядка', saved: 'сэкономлено на дешёвых станциях', perKm: 'расход на энергию за км',
    revenue: vat => `выручка, ${vat}`, profit: vat => `прибыль, ${vat}`, co2: 'кг CO₂', decisions: 'решения ИИ / утверждены людьми',
  },
  history: 'История', kept: 'Сохраняется после перезапуска', what: { orders: 'Заказы', approvals: 'Утверждения', decisions: 'Решения ИИ' },
  cantLoad: why => `Не удалось загрузить историю: ${why}`, empty: 'Пока ничего не сохранено.',
  col: {
    order: 'Заказ', route: 'Маршрут', load: 'Груз', status: 'Статус', vehicle: 'Машина', late: 'Опоздание', id: '№', decision: 'Решение', state: 'Состояние',
    by: 'Кто решил', when: 'Когда', who: 'Кто', what: 'Что',
  },
  state: { pending: 'ожидает', approved: 'утверждено', rejected: 'отклонено', expired: 'срок истёк' },
  savings: 'Отчёт об экономии', cantLoadSavings: why => `Не удалось загрузить отчёт об экономии: ${why}`,
  week: 'Неделя', weekOf: (label, week) => `неделя ${label} (${week})`, thisWeek: label => `Эта неделя (${label})`,
  exportCsv: 'Экспорт CSV', print: 'Печать', how: 'Как это посчитано',
  kind: 'Вид решения', auto: 'Решено автоматически', minutesEach: 'Минут на каждое вручную', minutesSaved: 'Сэкономлено минут',
  past: 'Отчёты за прошлые недели', fuelSaved: 'Экономия на топливе', lateAvoided: 'Предотвращено опозданий', autoDecisions: 'Автоматические решения', planningTime: 'Время на планирование',
  actions: 'Действия', open: 'Открыть', openFor: label => `Открыть отчёт: ${label}`, csvFor: label => `Скачать CSV: ${label}`,
}
