// Latvian: needs a native-speaker check
import type { Texts } from '../en/index.ts'
import { activity } from './activity.ts'
import { common } from './common.ts'
import { fleet } from './fleet.ts'
import { fuel } from './fuel.ts'
import { gtm } from './gtm.ts'
import { logs } from './logs.ts'
import { map } from './map.ts'
import { orders } from './orders.ts'
import { password } from './password.ts'
import { platform } from './platform.ts'
import { reports } from './reports.ts'
import { settings } from './settings.ts'
import { shell } from './shell.ts'
import { tour } from './tour.ts'

export { server } from './server.ts'
export const texts: Texts = { activity, common, fleet, fuel, gtm, logs, map, orders, password, platform, reports, settings, shell, tour }
