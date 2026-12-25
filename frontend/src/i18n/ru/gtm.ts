// Russian: needs a native-speaker check
import type { gtm as EN } from '../en/gtm.ts'
import { ru } from '../lang.ts'

export const gtm: typeof EN = {
  loading: 'Загружаем потенциальных клиентов…', title: 'Пилотные клиенты', status: { draft: 'Черновик', approved: 'Утверждено', sent: 'Отправлено', replied: 'Есть ответ' },
  opens: 'Открытия демо', researching: (done, todo) => `изучаем ${done}/${todo}…`, demoOpens: n => `демо открыто ${ru(n, 'раз', 'раза', 'раз')}`,
  score: 'Оценка соответствия', hide: 'Скрыть письмо', view: 'Показать письмо', gmail: 'Открыть в Gmail', markSent: 'Отметить: отправлено', markReplied: 'Отметить: есть ответ',
  siteRead: 'сайт прочитан', to: 'Кому', subject: 'Тема', copy: 'Копировать', approve: 'Утвердить', toDraft: 'Вернуть в черновики', website: 'Сайт',
  neverSent: 'Автоматически ничего не отправляется. Отправьте сами из Gmail и отметьте как отправленное.',
}
