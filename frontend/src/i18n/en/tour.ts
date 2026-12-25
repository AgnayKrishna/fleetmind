// The demo tour, step by step (components/Tour.tsx).
export const tour = {
  label: 'Demo tour', step: (i: number, n: number) => `Demo tour · ${i} of ${n}`, total: (min: number) => `About ${min} minutes in total`,
  end: 'End the tour', next: 'Next', say: 'Say:', withinLimits: 'within all limits',
  live: {
    title: 'A live fleet with an AI team',
    body: '30 trucks and vans driving in Latvia, simulated minute by minute. A team of AI agents dispatches, reroutes and plans fuel and service; people decide what matters.',
    say: '“This is the control centre. Everything you see moves live.”',
  },
  person: {
    title: 'Only what needs a person',
    body: 'Needs you, on the left, lists only decisions for a person, each with one button. Small, low-risk changes are applied by the AI team and logged, so nobody has to watch every truck.',
    say: '“The manager sees exceptions, not the whole fleet.”',
  },
  hours: {
    title: 'Driving-time co-pilot',
    body: 'EU rules 561/2006: a break after 4 h 30 of driving, 9 h a day (10 h twice a week), 56 h a week, 90 h in two weeks, daily and weekly rest.',
    shown: (v: string, driver: string, state: string) => `${v} (${driver}) is shown: ${state}`,
    never: 'Dispatch never plans past these limits.',
    say: '“FleetMind warns before a driver runs out of hours, not after.”',
  },
  money: {
    title: 'Orders, and which ones lose money',
    noPrices: 'Prices and margins are for the company admin only; dispatchers and guests see the orders, not the money. The admin view checks each order’s price against its cost and marks the ones that lose money.',
    body: 'The company admin sees each order’s price against its cost: fuel, driver time and tolls.',
    sample: 'The Baltic Wood order (sample) is priced below its cost, so it is marked “This order loses money”.',
    noSample: 'Orders priced below their cost are marked “This order loses money”.',
    quote: 'Quote gives a price that keeps the margin.',
    say: '“Every order is checked against what it really costs us.”',
  },
  email: {
    title: 'An order from an email',
    body: 'A customer email (sample) is pasted in. Simple rules, no paid AI, read the places, weight, cargo, deadline and customer in English, Latvian or Russian. Nothing is created until a person presses Create order.',
    look: 'Paste a customer email in English, Latvian or Russian and FleetMind fills in a draft order. Nothing is created until a person checks it. (Guests can look, so the dialog stays closed here.)',
    say: '“From a customer’s email to a checked order in seconds.”',
  },
  breakdown: {
    title: 'What if a truck breaks down?', one: (id: string) => `${id} breaks down`, any: 'A truck breaks down',
    body: 'tried on a copy of today: which deliveries become late and what it costs (repair, towing, late penalties). Nothing real changes.',
    say: '“We can test a bad day before it happens.”',
  },
  undo: {
    title: 'Undo teaches the team',
    body: 'Everything the AI team did by itself is listed with an Undo. FleetMind asks why and remembers it; the agents read those reasons next time. “Ask me first” turns that kind of decision into an approval.',
    say: '“People stay in charge, and the system learns from them.”',
  },
  real: {
    title: 'What is real and what is sample',
    body: 'Real: the routing services, the EU driving-time rules, the decision rules and the safety checks. Sample: the fleet and its movements, customers, prices and the fuel stations. Connecting real trackers and orders is the next step.',
    say: '“Questions?”',
  },
}
