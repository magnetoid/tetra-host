import type {
  BackupSchedule,
  Database,
  DatabaseBackup,
  DatabaseConnection,
  DatabaseEngine,
} from "@/contract/databases"

import { ok, refuse, type Answer } from "./answer"
import type { Store } from "./store"
import { rememberGiven } from "./waiting"

export const ENGINES: (DatabaseEngine & { port: number; scheme: string })[] = [
  { key: "postgres", label: "PostgreSQL", versions: ["17", "16", "15"], default_version: "17", supports_backup: true, port: 5432, scheme: "postgresql" },
  { key: "mysql", label: "MySQL", versions: ["8.4", "8.0"], default_version: "8.4", supports_backup: true, port: 3306, scheme: "mysql" },
  { key: "mariadb", label: "MariaDB", versions: ["11.4", "10.11"], default_version: "11.4", supports_backup: true, port: 3306, scheme: "mysql" },
  { key: "redis", label: "Redis", versions: ["7"], default_version: "7", supports_backup: false, port: 6379, scheme: "redis" },
]

export type StoredDatabase = {
  id: string
  project: string
  env: string
  name: string
  engine: string
  version: string
  running: boolean
  password: string
  cron: string
  keep: number
  createdAt: string
  /** Newest first. */
  backups: DatabaseBackup[]
}

const DAY = 24 * 60 * 60 * 1000
const BUSY = "A backup or restore is already running for this database."

function backup(id: string, at: Date, status: DatabaseBackup["status"], error = ""): DatabaseBackup {
  return {
    id, status, trigger: "schedule", size_bytes: status === "ok" ? 48_211_456 : 0, error,
    restore_status: "", restore_error: "", restored_at: null,
    created_at: at.toISOString(), finished_at: status === "running" ? null : new Date(at.getTime() + 41_000).toISOString(),
  }
}

/** One database of each engine, across two projects. One backup failed and one is running. */
export function sampleDatabases(now: Date): StoredDatabase[] {
  const ago = (days: number, hours = 0) => new Date(now.getTime() - days * DAY - hours * 3_600_000)
  const made = ago(90).toISOString()
  const base = { running: true, cron: "0 3 * * *", keep: 14, createdAt: made, env: "production" }
  return [
    {
      ...base, id: "db-harbor", project: "harbor-cafe", name: "database", engine: "postgres", version: "17",
      password: "sample-harbor-password",
      backups: [backup("b-harbor-3", ago(0, 2), "ok"), backup("b-harbor-2", ago(1, 2), "ok"), backup("b-harbor-1", ago(2, 2), "ok")],
    },
    {
      ...base, id: "db-atlas", project: "atlas-docs", name: "database", engine: "postgres", version: "17",
      password: "sample-atlas-password",
      backups: [
        backup("b-atlas-2", ago(0, 2), "error", "pg_dump: the connection to the server was lost."),
        backup("b-atlas-1", ago(1, 2), "ok"),
      ],
    },
    {
      ...base, id: "db-comments", project: "atlas-docs", name: "comments", engine: "mariadb", version: "11.4",
      password: "sample-comments-password", backups: [backup("b-comments-1", new Date(now.getTime() - 60_000), "running")],
    },
    { ...base, id: "db-cache", project: "atlas-docs", name: "cache", engine: "redis", version: "7", password: "sample-cache-password", cron: "", backups: [] },
    {
      ...base, id: "db-archive", project: "old-journal", name: "archive", engine: "mysql", version: "8.4",
      password: "sample-archive-password", backups: [backup("b-archive-1", ago(0, 2), "ok")],
    },
  ]
}

const engineOf = (db: StoredDatabase) => ENGINES.find((e) => e.key === db.engine)!

export function viewDatabase(db: StoredDatabase): Database {
  const engine = engineOf(db)
  return {
    id: db.id, name: db.name, engine: db.engine, engine_label: engine.label, version: db.version,
    status: db.running ? "running(1)" : "exited(1)", host: db.name, port: engine.port,
    supports_backup: engine.supports_backup, backup_cron: db.cron, backup_keep: db.keep, created_at: db.createdAt,
  }
}

function connection(db: StoredDatabase): DatabaseConnection {
  const engine = engineOf(db)
  const user = db.engine === "redis" ? "" : db.name.replaceAll("-", "_")
  const database = db.engine === "redis" ? "0" : user
  const url = db.engine === "redis"
    ? `redis://:${db.password}@${db.name}:${engine.port}/0`
    : `${engine.scheme}://${user}:${db.password}@${db.name}:${engine.port}/${database}`
  return { host: db.name, port: engine.port, user, database, password: db.password, url }
}

const busy = (db: StoredDatabase) => db.backups.some((b) => b.status === "running" || b.restore_status === "running")

/** Takes the database and its service out of the project. */
export function forgetDatabase(store: Store, id: string): void {
  store.databases = store.databases.filter((d) => d.id !== id)
  for (const project of store.projects) project.services = project.services.filter((s) => s.id !== id)
}

/** `/databases/*`. An environment's id is `project:environment` here. */
export function databases(
  store: Store, method: string, parts: string[], query: (name: string) => string | null,
  data: Record<string, unknown>, now: Date,
): Answer {
  const at = (pattern: string) => {
    const wanted = `${method} ${parts.join("/")}`.split("/")
    const given = pattern.split("/")
    return wanted.length === given.length && given.every((g, i) => g === "*" || g === wanted[i])
  }
  if (at("GET databases")) return ok(store.databases.map(viewDatabase))
  if (at("GET databases/engines")) return ok(ENGINES.map(({ port, scheme, ...e }) => e))
  if (at("POST databases")) return create(store, data, now)
  if (at("GET databases/schedule") || at("PATCH databases/schedule")) return schedule(store, method, query, data)

  const db = store.databases.find((d) => d.id === parts[1])
  if (!db) return refuse(404, "Database not found.")
  if (at("GET databases/*")) return ok(viewDatabase(db))
  if (at("DELETE databases/*")) {
    if (busy(db)) return refuse(409, "A backup or restore is running; try again when it finishes.")
    forgetDatabase(store, db.id)
    return ok({ message: "Database, data and backups removed." })
  }
  if (at("GET databases/*/connection")) return ok(connection(db))
  if (at("POST databases/*/link")) return link(store, db, data)
  if (at("GET databases/*/backups")) return ok(db.backups)
  if (at("POST databases/*/backups")) {
    if (!engineOf(db).supports_backup) return refuse(422, `${engineOf(db).label} backups are not supported yet.`)
    if (busy(db)) return refuse(409, BUSY)
    const made = { ...backup(`b-${db.id}-${now.getTime()}`, now, "ok"), trigger: "manual" }
    db.backups.unshift(made)
    return ok(made, 202)
  }
  if (at("POST databases/*/backups/*/restore")) {
    const found = db.backups.find((b) => b.id === parts[3])
    if (!found) return refuse(404, "Backup not found.")
    if (found.status !== "ok") return refuse(409, "Only a finished backup can be restored.")
    if (busy(db)) return refuse(409, BUSY)
    db.backups.unshift({ ...backup(`b-${db.id}-before-${now.getTime()}`, now, "ok"), trigger: "before_restore" })
    Object.assign(found, { restore_status: "ok", restored_at: now.toISOString() })
    return ok(found, 202)
  }
  if (at("DELETE databases/*/backups/*")) {
    if (!db.backups.some((b) => b.id === parts[3])) return refuse(404, "Backup not found.")
    db.backups = db.backups.filter((b) => b.id !== parts[3])
    return ok({ message: "Backup deleted." })
  }
  if (at("POST databases/*/*") && ["start", "stop", "restart"].includes(parts[2])) {
    db.running = parts[2] !== "stop"
    const service = store.projects.flatMap((p) => p.services).find((s) => s.id === db.id)
    if (service) service.state = db.running ? "running" : "stopped"
    const past = { start: "started", stop: "stopped", restart: "restarted" }[parts[2]]
    return ok({ message: `Database ${past}.` })
  }
  return refuse(404, "Not found.")
}

function link(store: Store, db: StoredDatabase, data: Record<string, unknown>): Answer {
  const project = store.projects.find((p) => p.slug === db.project)!
  const app = String(data.project ?? "")
  const key = String(data.key ?? "DATABASE_URL")
  const target = project.services.find((s) => s.kind === "app" && s.env === db.env && s.name === app)
  if (!target) return refuse(404, "App not found in this environment.")
  if (target.origin !== "git") {
    const came = target.origin === "template" ? "came from a template" : "was imported"
    return refuse(422, `Only an app deployed from Git can be connected: ${app} ${came}.`)
  }
  const variables = (project.variables[app] ??= [])
  rememberGiven(project, app)
  const value = `\${{${db.name}.url}}`
  const found = variables.find((v) => v.key === key)
  if (found) found.value = value
  else variables.push({ key, value, secret: false })
  return ok({ message: `${key} on ${app} now points at this database. Redeploy the app to use it.` })
}

/** An environment has one schedule: a database added or moved in takes it from the others there. */
export function adoptSchedule(store: Store, db: StoredDatabase): void {
  if (!db.cron) return
  const other = store.databases
    .filter((d) => d !== db && d.project === db.project && d.env === db.env && d.cron)
    .sort((a, b) => a.name.localeCompare(b.name))[0]
  if (other) Object.assign(db, { cron: other.cron, keep: other.keep })
}

function create(store: Store, data: Record<string, unknown>, now: Date): Answer {
  const name = String(data.name ?? "").trim().toLowerCase()
  const engine = ENGINES.find((e) => e.key === data.engine)
  if (!/^[a-z](?:[a-z0-9]|-(?!-)){2,31}$/.test(name) || name.endsWith("-")) {
    return refuse(422, "Use 3 to 32 lowercase letters, digits and single dashes, starting with a letter.")
  }
  if (!engine) return refuse(422, "Pick Postgres, MySQL, MariaDB or Redis.")
  const version = data.version ? String(data.version) : engine.default_version
  if (!engine.versions.includes(version)) return refuse(422, `${engine.label} ${version} isn't offered.`)
  if (store.databases.some((d) => d.name === name)) return refuse(409, `A database called ${name} already exists.`)
  const [slug, env] = String(data.environment_id ?? "").split(":")
  const project = store.projects.find((p) => p.slug === slug)
  const environment = project?.environments.find((e) => e.slug === env)
  if (!project || !environment) return refuse(404, "Environment not found.")
  if (environment.kind === "preview") return refuse(422, "A preview can't hold a database.")
  const id = `db-${name}-${store.counter++}`
  const db: StoredDatabase = {
    id, project: slug, env, name, engine: engine.key, version, running: true, password: `sample-${name}-password`,
    cron: engine.supports_backup ? "0 3 * * *" : "", keep: 7, createdAt: now.toISOString(), backups: [],
  }
  adoptSchedule(store, db)
  store.databases.push(db)
  project.services.push({
    id, kind: "database", name, detail: `${engine.label} ${version}`, origin: null, env, state: "running", everRan: true,
  })
  return ok(viewDatabase(db), 201)
}

function schedule(store: Store, method: string, query: (name: string) => string | null, data: Record<string, unknown>): Answer {
  const [slug, env] = (query("environment_id") ?? "").split(":")
  const project = store.projects.find((p) => p.slug === slug)
  if (!project || !project.environments.some((e) => e.slug === env)) return refuse(404, "Environment not found.")
  const here = store.databases.filter((d) => d.project === slug && d.env === env)
  const backedUp = here.filter((d) => engineOf(d).supports_backup)
  if (method === "PATCH") {
    const days = data.days === undefined ? undefined : Number(data.days)
    const time = data.time === undefined ? undefined : String(data.time)
    if (days !== undefined && !(Number.isInteger(days) && days >= 1 && days <= 90)) return refuse(422, "Keep backups for 1 to 90 days.")
    if (time !== undefined && !/^([01]\d|2[0-3]):[0-5]\d$/.test(time)) return refuse(422, "Enter a time such as 03:00.")
    if (!backedUp.length) return refuse(409, "There is no database here to back up yet.")
    const now = view(here, backedUp)
    const [hour, minute] = (time ?? now.time).split(":").map(Number)
    for (const db of backedUp) Object.assign(db, { cron: `${minute} ${hour} * * *`, keep: days ?? now.days })
  }
  return ok(view(here, backedUp))
}

function view(here: StoredDatabase[], backedUp: StoredDatabase[]): BackupSchedule {
  const first = backedUp[0]
  const time = first ? (([m, h]) => `${h.padStart(2, "0")}:${m.padStart(2, "0")}`)(first.cron.split(" ")) : "03:00"
  return {
    time,
    days: first?.keep ?? 7,
    databases: [...here].sort((a, b) => a.name.localeCompare(b.name)).map((d) => ({
      id: d.id, name: d.name, supports_backup: engineOf(d).supports_backup,
      last_backup_at: d.backups[0]?.created_at ?? null, last_status: d.backups[0]?.status ?? "",
    })),
  }
}
