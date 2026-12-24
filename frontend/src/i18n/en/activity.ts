// My shift, AI activity with Undo, autonomy numbers.
import { en } from '../lang.ts'

export const activity = {
  // ---------- my shift ----------
  myTrucks: 'My trucks', trucksOf: (n: number, all: number) => `${n} of ${all}`, assignedToYou: (admin: string) => `Assigned to you. Ask ${admin} to change them.`,
  noTrucks: 'No trucks assigned to you yet.', messageTo: (name: string) => `Message ${name}`,
  limit: (sum: string, admin: string) => `You can approve changes up to ${sum} cost impact. Bigger ones go to ${admin}, the company admin.`,
  noLimit: 'Decisions for a person, one clear button each.', clearTrucks: 'All clear on your trucks.', clearText: 'Low-risk decisions are applied by the AI team.',
  costWithin: (sum: string) => `Cost impact ${sum}, within your limit`, within: 'Within your limit', sentTo: (admin: string) => `Sent to ${admin} for approval`,
  otherOptions: 'See other options', messages: 'Driver messages', yourTrucks: 'your trucks',
  messagesHelp: 'Messages you sent and problems drivers reported from their phone page or Telegram.', noMessages: 'No messages yet this shift.',
  report: 'Driver report', youSent: 'You sent', messageHow: 'To message a driver, use the speech bubble next to their truck.',
  hours: (left: string, of: string, week: string) => `Driving time (EU 561/2006): ${left} left today of ${of}, ${week} left this week`,
  fortnight: '(two-week 90 h limit)', next: (what: string) => `Next: ${what}.`, longDays: (n: number) => `${en(n, '10 h day', '10 h days')} left this week.`,
  weeklyRestBy: (at: string) => `Weekly rest due by ${at}.`, hoursShort: (left: string, week: string) => `${left} left today · ${week} this week`,
  // ---------- AI activity ----------
  title: 'What your AI team did today', autoDecisions: (n: number) => `${en(n, 'decision', 'decisions')} made by itself`,
  savedFuel: (sum: string) => `${sum} saved at cheaper stations`, undoneByPeople: (n: number) => `${n} undone by people`,
  smallOnly: 'Small, low-risk changes only; anything bigger waits for you.', askFirst: 'Ask me first', asksFirst: 'asks first',
  turnOn: (kind: string) => `Turn on. ${kind}: waits for your approval`, turnOff: (kind: string) => `Turn off. ${kind}: automatic again`,
  onlyAdmin: (kind: string, on: boolean, admin: string) => `${kind}: ${on ? 'waits for approval' : 'automatic'}. Only ${admin} can change this.`,
  empty: 'Nothing yet today. When the AI team assigns, reroutes or books something by itself, it shows up here with an Undo.',
  undoneBy: (who: string) => `Undone by ${who}`, redoneBy: (who: string) => `Redone by ${who}`, atTime: (at: string) => `at ${at}`, someone: 'you',
  why: 'Why', alreadyDone: 'Already done, can’t be undone', cantRedo: (reason: string) => `Can’t redo: ${reason}`, details: 'Details',
  redo: 'Redo', redoing: 'Redoing…', undoing: 'Undoing…', redoTitle: (what: string) => `Redo: put back “${what}” if still possible`, undoTitle: (what: string) => `Undo: ${what}`,
  hint: {
    notReversible: 'Already done for real (for example a message that was sent), so it can’t be undone.', employee: 'You can undo AI actions on your own trucks only.',
    guest: 'Guests can look but not change anything.', superadmin: 'Super admins support companies but never undo their decisions.', other: 'Not allowed for your role.',
  },
  decision: 'Decision details', pick: 'Pick a decision to see why it was made.', undone: 'Undone', applied: 'Applied', byPerson: 'Approved by a person', byItself: 'Decided on its own',
  canUndo: 'Can be undone', cantUndo: 'Can’t be undone', order: (id: string) => `Order ${id}`,
  noNotes: 'The team’s notes from just before this decision are no longer in this browser’s log. Reports → AI decisions keeps them all.',
  vehicles: 'Vehicles', learned: 'What the team learned',
  learnedHelp: 'When someone undoes a decision, FleetMind asks why and remembers it. The agents read these reasons before the same kind of decision next time.',
  undid: (who: string, what: string) => `${who} undid: ${what}`, somebody: 'Someone', nowAsks: 'now asks first',
  redoHelp: 'Puts the action back if it is still possible; otherwise says why not.',
  undoThis: 'Undo this?', whyAsk: 'Why? The AI team remembers it next time.', reason: 'Reason', ownWords: 'Or say it in your own words',
  askNext: 'Ask me first next time', askNextHelp: (kind: string) => `${kind}: will wait for approval instead of happening by itself. You can turn it off on this page.`,
  wantAsk: (kind: string, admin: string) => `Want the AI team to ask first (${kind})? ${admin} can turn on “Ask me first”.`, alreadyAsks: (kind: string) => `Ask me first is already on: ${kind}.`,
  keep: 'Keep it',
  reasons: {
    assign: ['Wrong vehicle for this load', 'Driver needs rest', 'Customer asked for another truck', 'This order should wait'],
    reroute: ['The road is open again', 'The driver knows a faster way', 'Detour too long for this load'],
    service_trip: ['Vehicle is needed today', 'Service is already booked', 'Not due yet'],
    customer_notice: ['Customer already knew'],
    other: ['Not needed', 'Wrong decision', 'We handle this ourselves'],
  },
  // ---------- autonomy ----------
  autonomy: 'Autonomy', thisWeek: 'This week', autonomyRate: 'Autonomy rate', undoRate: 'Undo rate',
  counts: (auto: number, approval: number, undone: number) => `${auto} on its own · ${approval} needed approval · ${undone} undone`,
  week: 'Week', kindOfAction: 'Kind of action', onItsOwn: 'On its own', neededApproval: 'Needed approval',
  how: (autonomy: string, undo: string, week: string, counted: string) => `Autonomy rate: ${autonomy}. Undo rate: ${undo}. Weeks are ${week}. Counted: ${counted}.`,
}
