/** One AI app of the signed-in person, such as Claude, and the key made for it. */
export type AiApp = {
  id: string
  name: string
  /** Whether it may change things, or only look. */
  changes: boolean
  prefix: string
  createdAt: string
  lastUsedAt: string | null
  expiresAt: string | null
  expired: boolean
}

/** `GET /console/ai-apps`. `address` is the same for everybody: the key says who is asking. */
export type AiApps = { address: string; keys: AiApp[] }

/** `POST /console/ai-apps {name, changes, days}`: the key is shown this once. */
export type AiAppMade = AiApp & { address: string; secret: string }

/** What `days` may be. */
export const LASTS = [30, 90, 365] as const
