import { en } from '../lang.ts'

export const setup = {
  title: 'Set up your company', intro: 'Seven short steps. Everything you enter is saved at once, so you can stop and go on later.',
  steps: { company: 'Company details', depots: 'Depots', vehicles: 'Vehicles', drivers: 'Drivers', users: 'Users', tracker: 'GPS trackers', done: 'Done' },
  help: {
    company: 'These are printed on your invoices. Without them you can plan trips, but not make invoices.',
    depots: 'Where your vehicles start and end the day. You need at least one.',
    vehicles: 'Each truck and van, with its number plate and home depot. You need at least one.',
    drivers: 'The driver of each vehicle, with a phone number for the office.',
    users: 'Who can sign in: dispatchers in the office, and drivers on their phone.',
    tracker: 'Your vehicles show on the map once a tracker sends their position.',
  },
  stepOf: (n: number, all: number) => `Step ${n} of ${all}`, isDone: 'done', isSkipped: 'skipped', isNeeded: 'needed',
  next: 'Next', saveNext: 'Save and go on', skip: 'Skip for now', later: 'Go on later', needed: 'This step can’t be skipped: without it no order can be planned.',
  missingDetails: (what: string) => `Still empty: ${what}`,
  cantLoad: (why: string) => `Can’t load the setup: ${why}`,

  addDepot: 'Add a depot', addVehicle: 'Add a vehicle', addDriver: 'Add a driver', fromFile: 'Import from a file', add: 'Add',
  noDepots: 'No depots yet.', noVehicles: 'No vehicles yet.', noDrivers: 'No drivers yet.', depotFirst: 'Add a depot first: every vehicle needs a home.',
  depotName: 'Name', depotNameHint: 'For example, Main yard', lat: 'Latitude', lon: 'Longitude',
  depotHelp: 'Click the place on the map, or type the coordinates.', map: 'Map: click where the depot is',
  plate: 'Number plate', plateHint: 'For example, AB-1234', type: 'Type', home: 'Home depot', capacity: 'Load it can carry, kg', usual: 'Empty = the usual size for this type',
  size: 'Size and weight, for truck routes', height: 'Height, m', width: 'Width, m', length: 'Length, m', weight: 'Gross weight, kg', axles: 'Axles', odometer: 'Odometer, km',
  vehicleHelp: 'You can change all of this later by importing a file with the same plate.',
  driverName: 'Name', vehicle: 'Vehicle', noVehicle: 'No vehicle yet', phone: 'Phone', licence: 'Licence categories', driverHelp: 'To let the driver sign in on a phone, add a user in the next step.',
  added: (name: string) => `Added: ${name}`, removed: (name: string) => `Removed: ${name}`, removeOf: (name: string) => `Remove ${name}`,
  askRemove: (name: string) => `Remove ${name}?`, removeHelp: 'You can add it again at any time.', noDriver: 'no driver',

  readyTitle: 'Your company is ready', readyText: 'You can create your first order now. FleetMind plans only with your own vehicles; nothing here is sample data.',
  notReady: 'Not ready yet', stillNeeds: 'Your day can’t run without this:', openLater: 'Left for later. You find it in Settings:',
  noTracker: 'No GPS tracker is connected yet, so vehicles show “No position yet” until one is.',
  finish: 'Finish and open the map', toMap: 'Open the map', finished: 'Setup finished',

  banner: 'Your company setup isn’t finished.', go: 'Continue setup',
  waitingTitle: 'This company is still being set up', waiting: (admin: string) => `${admin} is still adding your vehicles. The map and orders appear here when that is done.`,
  waitingAnyone: 'The company admin is still adding the vehicles. The map and orders appear here when that is done.',
  emptyTitle: 'Your map is still empty', emptyText: 'Add a depot and your first vehicle, and the day can start.',

  again: 'Company setup', againHelp: 'Go through the steps again: details, depots, vehicles, drivers, users and trackers.', open: 'Open the setup',

  undoTitle: 'Bring the sample fleet back', undoUntil: (until: string) => `Possible until ${until}, or until the first order is made.`,
  undo: 'Undo the replacement', askUndo: 'Bring the sample fleet back?',
  undoHelp: (back: number, leave: string) => `${en(back, 'sample vehicle comes', 'sample vehicles come')} back.${leave ? ` These leave the fleet: ${leave}.` : ''}`,
  undone: (n: number) => `${en(n, 'sample vehicle is', 'sample vehicles are')} back`,
}
