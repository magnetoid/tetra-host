import type { AiApp } from "@/contract/ai-apps"
import type { DnsRecord, ZoneSettings } from "@/contract/domains"
import type { Environment, KeptData, Service } from "@/contract/projects"

import { sampleDatabases, type StoredDatabase } from "./databases"
import { sampleBackups, type SampleBackups } from "./backups"
import { sampleAiApps } from "./ai-apps"
import { sampleAccount, type SampleAccount } from "./account"
import { samplePlatform, type SamplePlatform } from "./platform"
import { sampleGitHub, type SampleGitHub } from "./github"
import { samplePanelMail, type SamplePanelMail } from "./panel-mail"
import { sampleTeam, type SampleTeam } from "./team"
import { sampleDomains } from "./domains"
import { sampleMail, type SampleMail } from "./mail"
import { sampleAddons, type SampleAddons } from "./addons"
import { sampleReseller, type SampleBucket, type SampleKey } from "./reseller"
import { sampleSchedules, type SampleJob, type SampleCheck } from "./schedules"
import { MANIFESTS, STARTS_OFF } from "./manifests"
import type { SampleDeployKey } from "./repositories"
import type { StoredVolume } from "./volumes"

/** In-memory data for trying the console. Everything here is invented. */

export type StoredDeployment = {
  id: string
  env: string
  app: string
  kind: "deployment" | "rollback" | "made_live"
  message: string | null
  author: string | null
  branch: string
  commit: string
  startedAt: Date
  cancelledAt: Date | null
  /** What happens once enough time has passed. */
  outcome: "ready" | "build_error" | "health_error" | "install_error" | "imported"
  timing: { code: number; build: number; health: number }
  /** The variables that it gave the app. Null when nobody knows, and not there while none of them were changed. */
  got?: string | null
  /** An installation from the marketplace: the app's name there. `timing` is then of its download, start and check. */
  installs?: string
  /** The repository it came from. Not there while that is the one in the app's settings. */
  repository?: string
}

/** The rest is worked out when it is read. */
export type StoredService = Omit<Service, "ref" | "address" | "deploying" | "coming" | "crashing" | "liveSince" | "busy" | "problems"> & {
  env: string
  /** What is wrong with it now, such as that it keeps crashing. */
  wrong?: string
  busy?: Service["busy"]
  /** Any version that goes live after this starts it again. */
  stoppedAt?: Date
}

export type StoredProject = {
  slug: string
  name: string
  address: string | null
  /** Their `id` is made up when they are read. */
  environments: (Omit<Environment, "id"> & { address: string | null })[]
  services: StoredService[]
  mainApp: string | null
  /** What apps left that were removed without their data. */
  kept?: (KeptData & { env: string })[]
  deployments: StoredDeployment[]
  /** What the next deployment of an app brings. */
  next: Record<string, { message: string; commit: string; outcome: "ready" | "health_error" }>
  /** Keyed by section, or `section:app` for settings that belong to one app. */
  settings: Record<string, Record<string, string>>
  /** Of each app in production. Previews and staging read them too. */
  variables: Record<string, { key: string; value: string; secret: boolean; /** The panel can't read it. */ lost?: boolean }[]>
  /** The folders that an app from Git keeps, by the app's id. */
  volumes?: Record<string, StoredVolume[]>
}

export type StoredZone = {
  id: string
  name: string
  status: string
  records: DnsRecord[]
  settings: ZoneSettings
  /** Its records and numbers can't be read. */
  broken: boolean
  /** Put into this project by hand. */
  project?: string
}

/** An own address of an app, and how far it has come. */
export type StoredAddress = {
  id: string
  hostname: string
  project: string
  env: string
  app: string
  step: "waiting" | "connecting" | "live"
  tries: number
}

export type Store = {
  /** The team's choice. */
  off: Set<string>
  /** The platform's. */
  offEverywhere: Set<string>
  /** Projects on GitHub that a platform admin hid from the marketplace's popular lists. */
  hiddenRepos: Set<string>
  /** What the team set for its plugins, by plugin and setting. */
  pluginSettings: Record<string, Record<string, string>>
  projects: StoredProject[]
  /** What was looked at last. Apps of these projects share names, which they can't on a server, and buttons only say the name. */
  seen: { slug: string; env: string } | null
  /** Where cards are on the map, by `{project}/{environment}` and card. */
  places: Map<string, Map<string, { x: number; y: number }>>
  zones: StoredZone[]
  addresses: StoredAddress[]
  mail: SampleMail
  databases: StoredDatabase[]
  /** Of apps, of the panel, and how they are set up. */
  backups: SampleBackups
  team: SampleTeam
  account: SampleAccount
  aiApps: AiApp[]
  /** All teams, their plans and credit, for Platform admin. */
  platform: SamplePlatform
  /** How the panel sends its own email, and what it sent. */
  panelMail: SamplePanelMail
  /** The panel's app at GitHub and the team's connection. Not set up at the start. */
  github: SampleGitHub
  /** The team's cron jobs and uptime checks, each in a project or in none. */
  cronJobs: SampleJob[]
  uptimeChecks: SampleCheck[]
  /** The team's buckets and AI keys, in the same way. */
  buckets: SampleBucket[]
  aiKeys: SampleKey[]
  /** The plan and services of each Cloudflare zone, for Add-ons. */
  addons: SampleAddons
  /** The team's deploy keys, by repository. */
  deployKeys: Map<string, SampleDeployKey>
  counter: number
}

/** Quick enough to watch. */
export const SAMPLE_TIMING = { code: 2, build: 6, health: 2 }
const PAST_TIMING = { code: 3, build: 41, health: 4 }
const DAY = 24 * 60 * 60 * 1000

const PRODUCTION: Omit<Environment, "id"> = { slug: "production", name: "Production", kind: "production" }

const app = (name: string, detail: string, origin: Service["origin"] = "git", env = "production") => ({
  id: env === "production" ? name : `${env}-${name}`,
  kind: "app" as const, name, detail, origin, env, state: "running" as const, everRan: true,
})
/** Its `id` is that of its database in `sampleDatabases`. */
const database = (id: string, name: string, detail: string) => ({
  id, kind: "database" as const, name, detail, origin: null, env: "production",
  state: "running" as const, everRan: true,
})

export function createStore(now: Date): Store {
  const store: Store = {
    off: new Set(STARTS_OFF),
    offEverywhere: new Set(MANIFESTS.filter((m) => m.starts_off).map((m) => m.key)),
    hiddenRepos: new Set(),
    pluginSettings: {},
    seen: null,
    projects: [],
    places: new Map(),
    ...sampleDomains(),
    mail: sampleMail(now),
    databases: sampleDatabases(now),
    backups: sampleBackups(now),
    team: sampleTeam(now),
    account: sampleAccount(now),
    aiApps: sampleAiApps(now),
    platform: samplePlatform(now),
    panelMail: samplePanelMail(now),
    github: sampleGitHub(now),
    ...sampleSchedules(now),
    ...sampleReseller(),
    addons: sampleAddons(),
    deployKeys: new Map(),
    counter: 0,
  }
  const past = (
    daysAgo: number,
    message: string | null,
    commit: string,
    more: Partial<StoredDeployment> = {},
  ): StoredDeployment => ({
    id: `d${++store.counter}`,
    env: "production",
    app: "web",
    kind: "deployment",
    message,
    author: message ? "Sam Reed" : null,
    branch: "main",
    commit,
    startedAt: new Date(now.getTime() - daysAgo * DAY),
    cancelledAt: null,
    outcome: "ready",
    timing: PAST_TIMING,
    ...more,
  })
  const buildSettings = { folder: "/", build: "pnpm build", start: "pnpm start" }
  const healthSettings = { path: "/health", seconds: "60" }

  store.projects = [
    {
      slug: "harbor-cafe",
      name: "Harbor Cafe",
      address: "harbor-cafe.example",
      environments: [
        { ...PRODUCTION, address: "harbor-cafe.example" },
        { slug: "new-menu", name: "new-menu", kind: "preview", address: "new-menu.harbor-cafe.example" },
      ],
      services: [
        app("web", "Next.js app, 212 MB of memory"),
        database("db-harbor", "database", "Postgres 17, 640 MB, backed up at 03:00"),
        app("web", "Next.js app, 198 MB of memory", "git", "new-menu"),
      ],
      mainApp: "web",
      deployments: [
        past(38, "First version", "1f0c3a9b2"),
        past(27, "Opening hours on every page", "5a72e1d04"),
        past(19, "Book a table online", "c90b4f7e1"),
        past(14, "Try new photos", "77d3a1c58", { outcome: "build_error", author: "Ada Lind" }),
        past(13, "New photos, smaller files", "b6e2094fd", { author: "Ada Lind" }),
        past(6, "Allergy labels on the menu", "e4418c3aa"),
        past(2, "Christmas opening hours", "30fa97b6c"),
        past(1, "Menu as a list with prices", "9d51c7e20", { env: "new-menu", branch: "new-menu", author: "Ada Lind" }),
      ],
      next: { web: { message: "Winter drinks", commit: "a83d5f1b7", outcome: "ready" } },
      settings: {
        "git:web": { repository: "github.com/northlight/harbor-cafe", branch: "main", pushes: "previews" },
        "build:web": { ...buildSettings },
        "health-check:web": { ...healthSettings },
        "ai-access": { limit: "20" },
      },
      variables: {
        web: [
          { key: "DATABASE_URL", value: "${{database.url}}", secret: false },
          { key: "MAIL_PASSWORD", value: "sample", secret: true },
          { key: "SITE_NAME", value: "Harbor Cafe", secret: false },
        ],
      },
    },
    {
      slug: "atlas-docs",
      name: "Atlas Docs",
      address: "atlas-docs.example",
      environments: [
        { ...PRODUCTION, address: "atlas-docs.example" },
        { slug: "staging", name: "Staging", kind: "staging", address: "staging.atlas-docs.example" },
      ],
      services: [
        app("web", "Astro site, 96 MB of memory"),
        app("api", "Python app, 180 MB of memory"),
        database("db-atlas", "database", "Postgres 17, 2.1 GB, backed up at 03:00"),
        database("db-comments", "comments", "MariaDB 11.4, 120 MB, backing up now"),
        database("db-cache", "cache", "Redis 7, 18 MB"),
        app("web", "Astro site, 94 MB of memory", "git", "staging"),
        app("api", "Python app, 171 MB of memory", "git", "staging"),
      ],
      mainApp: "web",
      deployments: [
        past(24, "Search across all guides", "0be71d9c3"),
        past(21, "Faster search index", "d1172ac95", { app: "api" }),
        past(12, "Dark mode", "4cc08e1fa"),
        past(9, "Rate limits for public keys", "88fb230d1", { app: "api" }),
        past(3, "Version picker in the side menu", "2e95d6b70"),
        past(2, "Version picker in the side menu", "2e95d6b70", { env: "staging", branch: "staging" }),
        past(2, "Typed search answers", "6a09cf4e8", { env: "staging", branch: "staging", app: "api" }),
      ],
      next: {
        web: { message: "Copy button on code samples", commit: "f7c21b8e4", outcome: "ready" },
        api: { message: "Typed search answers", commit: "6a09cf4e8", outcome: "health_error" },
      },
      settings: {
        "git:web": { repository: "github.com/northlight/atlas-web", branch: "main", pushes: "previews" },
        "git:api": { repository: "github.com/northlight/atlas-api", branch: "main", pushes: "previews" },
        "build:web": { ...buildSettings },
        "build:api": { folder: "/", build: "pip install -r requirements.txt", start: "uvicorn main:app" },
        "health-check:web": { path: "/", seconds: "60" },
        "health-check:api": { path: "/ready", seconds: "30" },
        "ai-access": { limit: "20" },
      },
      variables: {},
    },
    {
      slug: "field-notes",
      name: "Field Notes",
      address: "field-notes.example",
      environments: [{ ...PRODUCTION, address: "field-notes.example" }],
      services: [app("web", "Node app, 120 MB of memory")],
      mainApp: "web",
      deployments: [
        past(17, "First version", "ab10e7f35"),
        past(8, "Photos in notes", "c3d9012be"),
        past(0.4, "Import notes from a file", "f7714e0c2", { outcome: "build_error" }),
      ],
      next: { web: { message: "Import notes from a file", commit: "08ce5da19", outcome: "ready" } },
      settings: {
        "git:web": { repository: "github.com/northlight/field-notes", branch: "main", pushes: "previews" },
        "build:web": { ...buildSettings },
        "health-check:web": { ...healthSettings },
        "ai-access": { limit: "20" },
      },
      variables: {},
      volumes: { web: [{ name: "uploads", path: "/app/uploads", attached: true, runs: "/app/uploads", holds: true, changed: 0 }] },
    },
    {
      slug: "old-journal",
      name: "Old Journal",
      address: "old-journal.example",
      environments: [{ ...PRODUCTION, address: "old-journal.example" }],
      services: [app("web", "Imported app, 310 MB of memory", "imported"), database("db-archive", "archive", "MySQL 8.4, 1.4 GB, backed up at 03:00")],
      mainApp: "web",
      deployments: [past(11, null, "", { outcome: "imported", branch: "" })],
      next: {},
      settings: {
        "ai-access": { limit: "20" },
      },
      variables: {},
    },
    {
      slug: "spring-campaign",
      name: "Spring Campaign",
      address: null,
      environments: [{ ...PRODUCTION, address: null }],
      services: [],
      mainApp: null,
      deployments: [],
      next: {},
      settings: { "ai-access": { limit: "20" } },
      variables: {},
    },
  ]
  return store
}
