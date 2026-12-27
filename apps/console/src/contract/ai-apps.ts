/** What a person lets an AI app do, in the words of `/console/ai-apps`. */
export type AiAppMay = "look" | "change"

/** The choices, for a key and for an app that signs in. */
export const AI_APP_MAY: readonly { may: AiAppMay; label: string; about: string }[] = [
  { may: "look", label: "Only look", about: "It sees what you see: projects, logs, domains and databases, but no passwords." },
  { may: "change", label: "Look and make changes", about: "It can also deploy, restart, change variables, make databases, and add or delete mail domains, mail aliases and previews. It is told to ask you before each change." },
]

/** One AI app of the signed-in person, such as Claude: a key made for it, or a connection it signed in for. */
export type AiApp = {
  id: string
  name: string
  /** Whether it may change things, or only look. */
  changes: boolean
  prefix: string
  /** The website of an app that signed in. null for a key. */
  host: string | null
  createdAt: string
  lastUsedAt: string | null
  expiresAt: string | null
  expired: boolean
}

/** `GET /console/ai-apps`. `address` is the same for everybody. `signIn`: apps can connect by signing in, too. */
export type AiApps = { address: string; signIn: boolean; keys: AiApp[] }

/** `POST /console/ai-apps {name, changes, days}`: the key is shown this once. */
export type AiAppMade = AiApp & { address: string; secret: string }

/** What `days` may be. */
export const LASTS = [30, 90, 365] as const
