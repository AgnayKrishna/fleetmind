// Latvian: needs a native-speaker check
import type { Texts } from '../en/index.ts'
import { activity } from './activity.ts'
import { common } from './common.ts'
import { fleet } from './fleet.ts'
import { map } from './map.ts'
import { orders } from './orders.ts'
import { password } from './password.ts'
import { shell } from './shell.ts'
import { tour } from './tour.ts'

export { server } from './server.ts'
export const texts: Texts = { activity, common, fleet, map, orders, password, shell, tour }
