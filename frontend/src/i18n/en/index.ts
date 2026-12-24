import { activity } from './activity.ts'
import { common } from './common.ts'
import { fleet } from './fleet.ts'
import { map } from './map.ts'
import { orders } from './orders.ts'
import { password } from './password.ts'
import { shell } from './shell.ts'
import { tour } from './tour.ts'

export const EN = { activity, common, fleet, map, orders, password, shell, tour }
export type Texts = typeof EN
