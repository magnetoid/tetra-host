/** `stopped`: it should watch and doesn't answer. */
export type WatchState = "off" | "starting" | "watching" | "stopped"

/** What an attack was aimed at. `project` is "" when no project of this team has it, `account` is for platform admins only. */
export type AttackTarget = { project: string; projectName: string; app: string; host: string; account: string; attacks: number }

/** `GET /console/security/attacks/summary`. */
export type AttackSummary = {
  watch: { state: WatchState; seenAt: string | null }
  period: string
  /** Of all accounts, for a platform admin. `byProject` is always of the own team. */
  wholeServer: boolean
  /** Whether any attack is kept, also one before this time. */
  ever: boolean
  attacks: number
  addresses: number
  apps: number
  points: { date: string; attacks: number }[]
  targets: AttackTarget[]
  tried: { label: string; attacks: number }[]
  byProject: Record<string, { attacks: number; by: number[] }>
}

export type Attack = {
  id: number
  address: string
  /** Two letters, or "". */
  country: string
  tried: string
  target: AttackTarget
  requests: number
  beganAt: string
  at: string
}

/** `GET /console/security/attacks`. */
export type Attacks = { attacks: Attack[]; total: number; page: number; pages: number; tried: string[] }

/** `GET /console/security/attacks/from/{address}`. */
export type FromAddress = {
  address: string
  country: string
  total: number
  firstAt: string
  lastAt: string
  attacks: (Attack & { asked: { method: string; path: string; status: string }[] })[]
}

/** `GET` and `PUT /admin/security`. */
export type AttackWatch = {
  wanted: boolean
  state: WatchState
  seen_at: string | null
  problem: string
  version: string
  router: boolean
}
