/** Shapes of the project endpoints. The sample backend follows them now, the real one in stage 3. */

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
  log: string
  failure: { title: string; advice: string } | null
  canRollBack: boolean
}

export type Environment = { slug: string; name: string; kind: "production" | "staging" | "preview" }

export type Service = {
  id: string
  kind: "app" | "database"
  name: string
  detail: string
  state: "running" | "stopped"
  /** How an app was added. Null for databases. */
  origin: "git" | "imported" | "template" | null
}

export type ProjectSummary = {
  slug: string
  name: string
  address: string | null
  state: "live" | "stopped" | "empty"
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

export type CronJob = { name: string; schedule: string; lastRun: string | null; ok: boolean }

export type VisitorsCard = { total: number; days: number[] }
export type UptimeCard = { up: boolean; outages: number; since: string }
export type ErrorsCard = { count: number }
export type StorageCard = { files: number }
