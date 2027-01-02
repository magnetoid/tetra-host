/** Shapes of the project endpoints: `app/modules/console` in the backend, and the sample here. */

/** The last four are an installation from the marketplace. */
export type StepName = "code" | "build" | "health" | "live" | "prepare" | "download" | "start" | "check"
export type Step = {
  name: StepName
  state: "done" | "running" | "failed" | "waiting"
  seconds: number | null
  /** The line of the log it began at, from 0. Null or missing when that isn't known. */
  line?: number | null
}

export type Deployment = {
  id: string
  app: string
  kind: "deployment" | "rollback" | "made_live"
  status: "queued" | "building" | "ready" | "error" | "cancelled"
  /** Null when the backend never learned it. The panel then shows the short commit instead. */
  message: string | null
  author: string | null
  branch: string
  commit: string
  createdAt: string
  /** When visitors started seeing it. Null when they never did. */
  liveAt: string | null
  seconds: number | null
  steps: Step[]
  /** These two are only filled when one deployment is asked for, not in lists. */
  log: string
  failure: { title: string; advice: string } | null
  canRollBack: boolean
}

/** `id` places a new service there. */
export type Environment = { id: string; slug: string; name: string; kind: "production" | "staging" | "preview" }

/** What is wrong with a service, in a few words. */
export type Problem = {
  what: string
  /** Which deployment failed and when. Null and empty when it isn't about a deployment. */
  at: string | null
  deployment: string
  /** When the version was deployed that runs all the same. */
  still: string | null
}

export type Service = {
  id: string
  kind: "app" | "database"
  name: string
  /** What its own page is found by: the database's id, or the app's name. */
  ref: string
  detail: string
  /** Unknown when the server couldn't be asked. */
  state: "running" | "stopped" | "unknown"
  /** Where people open an app that has run. Null for databases. */
  address: string | null
  /** How an app was added. Null for databases. */
  origin: "git" | "imported" | "template" | null
  /** False for an app whose first deployment failed. It goes along when the project is deleted. */
  everRan: boolean
  /** A new version of the app is on its way. False for databases. */
  deploying: boolean
  /** The deployment that waits or works. It can be cancelled until its image is built. */
  coming: { deployment: string; canCancel: boolean } | null
  /** Nothing of it runs: Docker starts it again and again, because it keeps stopping. */
  crashing: boolean
  /** Since when visitors see the version that is live. Null for databases, and for an app that never was. */
  liveSince: string | null
  /** What is being done with it. Nothing is wrong meanwhile. */
  busy: "restoring" | "starting" | "deploying" | null
  /** The first is how it is now, a failed deployment comes after that. */
  problems: Problem[]
}

/** One of the containers an app is made of. */
export type Part = {
  name: string
  image: string
  /** `finished` did its work and ended, `failed` ended with an error, `paused` stands still since a backup. */
  state: Service["state"] | "crashing" | "paused" | "failed" | "finished"
}

/**
 * `GET /console/projects/{slug}/apps/{app}`. `partsNote` says why the parts can't be told now, `waiting` whether its
 * variables were changed since it was deployed, null when nobody knows.
 */
export type AppDetail = { service: Service; live: Deployment | null; parts: Part[]; partsNote: string; waiting: boolean | null }

/** What the person asking has of it. Somebody who wasn't limited has `all`, as their role allows. */
export type ProjectAccess = "all" | "look" | "mail" | "look_and_mail"

export type ProjectSummary = {
  slug: string
  name: string
  address: string | null
  /** Unknown when the server couldn't be asked. */
  state: "live" | "stopped" | "unknown" | "empty"
  deployments: Deployment[]
  mainApp: string | null
  /** What is being done with its main app. */
  busy: Service["busy"]
  /** Of all services in production, those of the main app first. */
  problems: ProjectProblem[]
  access: ProjectAccess
}

/** `ref` finds the service's own page. */
export type ProjectProblem = Problem & { service: string; kind: Service["kind"]; ref: string; main: boolean }

export type ProjectDetail = {
  slug: string
  name: string
  environments: Environment[]
  environment: Environment
  address: string | null
  services: Service[]
  mainApp: string | null
  live: Deployment | null
  /** Of the open environment. */
  keptData: KeptData[]
  access: ProjectAccess
}

/** A removed app whose data is still on the server. Its name stays taken until that is deleted. */
export type KeptData = { id: string; name: string; removedAt: string }

export type AppAdded = { slug: string; app: string; deploymentId: string }

export type LogLevel = "error" | "warning" | "info"
export type LogLine = {
  /** Null for a line that Docker added itself. */
  time: string | null
  /** Empty when the app has only one. */
  container: string
  level: LogLevel
  text: string
  /** Part of the error or warning above it, such as a line of a stack trace. */
  follows: boolean
}
/** Oldest first. `more` says that older lines are left out. */
export type Logs = { lines: LogLine[]; more: boolean }
/** `errors` counts those in the newest `checked` lines. `note` says why there are no lines. */
export type LogsCard = { app: string | null; note: string; lines: LogLine[]; errors: number; checked: number }

/** A null value is a secret, which the backend never gives back. */
export type Variable = { key: string; value: string | null; secret: boolean }
export type Variables = {
  variables: Variable[]
  /** In a preview, which uses the variables of its app. */
  readOnly: boolean
  /** Services whose details a value can take over, written as ${{service.field}}. */
  references: { service: string; fields: string[] }[]
  /** Whether the app runs with others than these. Null when nobody knows. */
  waiting: boolean | null
  /** The commit to deploy to apply them without newer code. Empty when there is none. */
  applies: string
  /** Those to enter again: they can't be read or filled in, and a deployment would fail. */
  unreadable: string[]
}

/** `GET /console/projects/{slug}/cron-jobs`. `ok` is false when the last run failed; `detail` says how it went. */
export type CronJob = {
  id: string
  name: string
  /** Five parts: minute, hour, day, month and weekday. */
  schedule: string
  url: string
  method: "GET" | "POST" | "HEAD"
  enabled: boolean
  lastRun: string | null
  ok: boolean
  detail: string
}
/** `unlinked` are the team's jobs of no project, made before projects had them. */
export type CronJobs = { jobs: CronJob[]; unlinked: CronJob[] }
/** `GET …/cron-jobs/{id}/runs`, newest first. */
export type CronRun = { ok: boolean; detail: string; durationMs: number; at: string }

export type UptimeStatus = "up" | "down" | "unknown"
/** A check went up or down. Kept for 90 days. */
export type UptimeChange = { status: UptimeStatus; at: string }
export type UptimeCheck = {
  id: string
  name: string
  url: string
  enabled: boolean
  status: UptimeStatus
  checkedAt: string | null
  latencyMs: number
  detail: string
  /** The newest first. */
  changes: UptimeChange[]
}
/** `GET /console/projects/{slug}/uptime`. `alertsTo` names the team's webhooks that get alerts. */
export type Uptime = { checks: UptimeCheck[]; unlinked: UptimeCheck[]; alertsTo: string[] }

/** `note` says why there is nothing to count, such as no app yet. */
export type VisitorsCard = { total: number; days: number[]; note: string }
/** The checks that are on. `outages` are of the last 30 days; `since` is null before the first check. */
export type UptimeCard = { checks: { name: string; status: UptimeStatus }[]; outages: number; since: string | null }
/** `…/cards/storage`: the labels of the project's buckets. */
export type StorageCard = { buckets: string[] }

/** A Cloudflare R2 bucket. `name` is its name at R2, `label` the one it was given here. */
export type Bucket = { name: string; label: string; endpoint: string }
/** `…/storage`: `unlinked` are the team's buckets of no project. `configured`: new ones can be made. */
export type Storage = { buckets: Bucket[]; unlinked: Bucket[]; configured: boolean }
/** The credentials are shown this once. */
export type BucketMade = { bucket: Bucket; accessKeyId: string; secretAccessKey: string }
/** `GET /storage/buckets`: all the team's buckets. */
export type TeamBucket = { name: string; display_name: string; endpoint: string; project: string }

/** An AI key. `used` is this month's spending in dollars; `known` is false when OpenRouter didn't answer. */
export type AiKey = { hash: string; label: string; limit: number | null; used: number; disabled: boolean; known: boolean }
export type AiAccess = { keys: AiKey[]; unlinked: AiKey[]; configured: boolean }
/** The secret is shown this once. Apps send it to `baseUrl`. */
export type AiKeyMade = { key: AiKey; secret: string; baseUrl: string }
/** `GET /ai/keys`: all the team's keys. */
/**
 * `GET /ai/keys`: all the team's AI keys. `usage` is since the key was made and `usage_monthly` this month's, when
 * OpenRouter says; `unknown` when OpenRouter didn't answer for it.
 */
export type TeamAiKey = {
  hash: string
  label: string
  limit: number | null
  usage: number
  usage_monthly: number | null
  unknown: boolean
  disabled: boolean
  project: string
}

/** `GET /account/monitors`: all the team's checks. `project` is the address of its project, empty for none. */
export type TeamCheck = { id: string; name: string; url: string; status: UptimeStatus; project: string }
/** `GET /jobs`: all the team's cron jobs, in the same way. */
export type TeamJob = { id: string; name: string; cron: string; url: string; method: string; project: string }
