// Pilot leads (FleetMind staff only). The drafted e-mails themselves stay in the language they were written in.
import { en } from '../lang.ts'

export const gtm = {
  loading: 'Loading leads…', title: 'Pilot leads', status: { draft: 'Draft', approved: 'Approved', sent: 'Sent', replied: 'Replied' },
  opens: 'Demo opens', researching: (done: number, todo: number) => `researching ${done}/${todo}…`, demoOpens: (n: number) => en(n, 'demo open', 'demo opens'),
  score: 'Fit score', hide: 'Hide email', view: 'View email', gmail: 'Open in Gmail', markSent: 'Mark sent', markReplied: 'Mark replied',
  siteRead: 'website read', to: 'To', subject: 'Subject', copy: 'Copy', approve: 'Approve', toDraft: 'Back to draft', website: 'Website',
  neverSent: 'Nothing is sent automatically. Send it yourself from Gmail, then mark it sent.',
}
