// Reports: today's totals, the saved history and the weekly savings report.
export const reports = {
  tile: {
    delivered: 'delivered', onTime: 'on time', km: 'km driven', fuel: 'fuel and charging', saved: 'saved at cheaper stations', perKm: 'energy cost per km',
    revenue: (vat: string) => `revenue, ${vat}`, profit: (vat: string) => `profit, ${vat}`, co2: 'kg CO₂', decisions: 'AI decisions / approved by people',
  },
  history: 'History', kept: 'Kept across restarts', what: { orders: 'Orders', approvals: 'Approvals', decisions: 'AI decisions' },
  cantLoad: (why: string) => `Couldn't load the history: ${why}`, empty: 'Nothing saved yet.',
  col: {
    order: 'Order', route: 'Route', load: 'Load', status: 'Status', vehicle: 'Vehicle', late: 'Late', id: 'Id', decision: 'Decision', state: 'State',
    by: 'Decided by', when: 'When', who: 'Who', what: 'What',
  },
  state: { pending: 'pending', approved: 'approved', rejected: 'rejected', expired: 'expired' },
  // ---------- savings report ----------
  savings: 'Savings report', cantLoadSavings: (why: string) => `Couldn't load the savings report: ${why}`,
  week: 'Week', weekOf: (label: string, week: string) => `week ${label} (${week})`, thisWeek: (label: string) => `This week (${label})`,
  exportCsv: 'Export CSV', print: 'Print', how: 'How it was worked out',
  kind: 'Kind of decision', auto: 'Handled automatically', minutesEach: 'Minutes each by hand', minutesSaved: 'Minutes saved',
  past: "Past weeks' reports", fuelSaved: 'Fuel saved', lateAvoided: 'Late avoided', autoDecisions: 'Automatic decisions', planningTime: 'Planning time',
  actions: 'Actions', open: 'Open', openFor: (label: string) => `Open the report for ${label}`, csvFor: (label: string) => `Download CSV for ${label}`,
}
