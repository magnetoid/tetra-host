/** Shapes of the project endpoints: `app/modules/console` in the backend, and the sample here. */

export type StepName = "code" | "build" | "health" | "live"
export type Step = {
  name: StepName
  state: "done" | "running" | "failed" | "waiting"
  seconds: number | null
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

export type Service = {
  id: string
  kind: "app" | "database"
  name: string
  /** What its own page is found by: the database's id, or the app's name. */
  ref: string
  detail: string
  /** Unknown when the server couldn't be asked. */
  state: "running" | "stopped" | "unknown"
  /** How an app was added. Null for databases. */
  origin: "git" | "imported" | "template" | null
  /** False for an app whose first deployment failed. It goes along when the project is deleted. */
  everRan: boolean
}

export type ProjectSummary = {
  slug: string
  name: string
  address: string | null
  /** Unknown when the server couldn't be asked. */
  state: "live" | "stopped" | "unknown" | "empty"
  deployments: Deployment[]
}

export type ProjectDetail = {
  slug: string
  name: string
  environments: Environment[]
  environment: Environment
  address: string | null
  services: Service[]
  mainApp: string | null
  live: Deployment | null
}

export type AppAdded = { slug: string; app: string; deploymentId: string }

/** Oldest first. */
export type Logs = { lines: string[] }

/** A null value is a secret, which the backend never gives back. */
export type Variable = { key: string; value: string | null; secret: boolean }
export type Variables = {
  variables: Variable[]
  /** In a preview, which uses the variables of its app. */
  readOnly: boolean
  /** Services whose details a value can take over, written as ${{service.field}}. */
  references: { service: string; fields: string[] }[]
}

export type CronJob = { name: string; schedule: string; lastRun: string | null; ok: boolean }

/** `note` says why there is nothing to count, such as no app yet. */
export type VisitorsCard = { total: number; days: number[]; note: string }
export type UptimeCard = { up: boolean; outages: number; since: string }
export type ErrorsCard = { count: number }
export type StorageCard = { files: number }
