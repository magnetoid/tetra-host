import type {
  AdminBackups, Backup, BackupItem, BackupPlan, BackupStorage, MailServerBackups, ProjectBackups, TeamBackups,
} from "@/contract/backups"

import { ok, refuse, type Answer } from "./answer"
import { sampleMail } from "./mail"
import { DELETED, heldNow, type SampleMailBackups } from "./mail-backups"
import type { Store } from "./store"

type StoredBackup = Backup & { env: string }

export type SampleBackups = {
  /** The recovery key, until it was confirmed. */
  key: string
  confirmedAt: string | null
  storage: BackupStorage
  /** By environment, as `project:environment`. */
  plans: Record<string, BackupPlan>
  /** What an app keeps, by `project:environment` and app. */
  items: Record<string, Record<string, Omit<BackupItem, "last">[]>>
  /** The newest first. */
  made: StoredBackup[]
  panel: Backup[]
  mail: SampleMailBackups
  otherTeams: TeamBackups[]
}

const HOUR = 3_600_000
const DAY = 24 * HOUR
const GB = 1024 ** 3
const MAIL = { key: "mail", kind: "mail", label: "The mail server" }
const NO_STORAGE: BackupStorage = { connected: false, bucket: "", key_id: "", protected: false, problem: "", checked_at: null }

const later = (at: Date, days: number) => new Date(at.getTime() + days * DAY).toISOString()

function backup(id: string, app: string, item: Omit<BackupItem, "last">, at: Date, more: Partial<Backup> = {}): Backup {
  return {
    id, app, item: item.key, label: item.label, kind: item.kind, trigger: "scheduled", status: "ok", error: "", note: "",
    size_bytes: 224_395_264, here: true, here_until: later(at, 3), away: true, away_until: later(at, 30), away_status: "ok",
    away_error: "", suspicious: false, restore_status: "", restore_error: "", restored_at: null,
    created_at: at.toISOString(), finished_at: new Date(at.getTime() + 48_000).toISOString(), ...more,
  }
}

/** Set up and working, with one copy that failed and one app whose files may not restore. */
export function sampleBackups(now: Date): SampleBackups {
  const ago = (hours: number) => new Date(now.getTime() - hours * HOUR)
  const files = (key: string, label: string) => ({ key: `files:${key}`, kind: "files", label })
  const menu = files("harbor-cafe_uploads", "app files, /app/uploads")
  const visits = { key: "database:visits", kind: "postgres", label: "visits (PostgreSQL)" }
  const search = files("atlas-docs_index", "api files, /data")
  const notes = files("field-notes_uploads", "app files, /app/uploads")
  const panel = { key: "panel", kind: "panel", label: "The panel" }
  const mail = [...heldNow({ mail: sampleMail(now) }), DELETED]
  const ofMail = (id: string, hours: number, more: Partial<Backup> = {}) => ({ held: mail, ...backup(id, "", MAIL, ago(hours), { size_bytes: 5.1 * GB, ...more }) })
  const noCopy = { away: false, away_until: null, away_status: "error" as const, away_error: "The storage didn't answer." }
  return {
    key: "", confirmedAt: ago(60 * 24).toISOString(),
    storage: {
      connected: true, bucket: "northlight-backups", key_id: "0051sample", protected: true, problem: "", checked_at: ago(5).toISOString(),
    },
    plans: {},
    items: {
      "harbor-cafe:production": { web: [visits, menu] },
      "atlas-docs:production": { web: [], api: [search] },
      "field-notes:production": { web: [notes] },
    },
    made: [
      { env: "harbor-cafe:production", ...backup("bk-menu-2", "web", menu, ago(2)) },
      { env: "harbor-cafe:production", ...backup("bk-visits-2", "web", visits, ago(2.1), { size_bytes: 66_060_288 }) },
      { env: "harbor-cafe:production", ...backup("bk-menu-1", "web", menu, ago(26)) },
      { env: "harbor-cafe:production", ...backup("bk-visits-1", "web", visits, ago(26.1), { size_bytes: 65_011_712 }) },
      { env: "atlas-docs:production", ...backup("bk-search-1", "api", search, ago(2), { note: "Copied as files, may not restore" }) },
      { env: "field-notes:production", ...backup("bk-notes-2", "web", notes, ago(2), { ...noCopy, size_bytes: 9_437_184, suspicious: true }) },
      { env: "field-notes:production", ...backup("bk-notes-1", "web", notes, ago(26)) },
    ],
    panel: [backup("bk-panel-1", "", panel, ago(2.5), { size_bytes: 4_194_304 })],
    mail: {
      every: 6,
      made: [ofMail("bk-mail-3", 4, { note: "4 messages came or were moved meanwhile. They are in the next backup." }), ofMail("bk-mail-2", 10), ofMail("bk-mail-1", 28)],
      restores: [{
        address: "press@northlight.example", id: "mr-1", folder: "Restored 20 Dec", status: "ok", error: "", messages: 1204,
        backup_at: ago(28).toISOString(), created_at: ago(3).toISOString(), finished_at: ago(2.9).toISOString(),
      }],
    },
    otherTeams: [
      { team: "Old Mill", last_at: ago(50).toISOString(), failed: 1, late: 0, here_bytes: 1.2 * GB, away_bytes: 1.4 * GB },
    ],
  }
}

const DEFAULT_PLAN: BackupPlan = { time: "03:00", days_here: 3, days_away: 30, paused_apps: [] }

/** Without what only the sample keeps. */
const shown = ({ env: _, ...rest }: StoredBackup): Backup => rest

/** `/backups/*`. An environment's id is `project:environment` here. */
export function backups(
  store: Store, method: string, parts: string[], query: (name: string) => string | null, data: Record<string, unknown>, now: Date,
): Answer {
  const { backups: all } = store
  if (method === "POST" && parts[2] === "restore") return restore(all, parts[1], data, now)
  const env = query("environment_id") ?? ""
  const [slug, name] = env.split(":")
  const project = store.projects.find((p) => p.slug === slug)
  const environment = project?.environments.find((e) => e.slug === name)
  if (!project || !environment) return refuse(404, "There is no such backup or project.")
  const names = environment.kind === "preview" ? [] : project.services.filter((s) => s.kind === "app" && s.env === name).map((s) => s.name)
  const plan = (all.plans[env] ??= structuredClone(DEFAULT_PLAN))
  const here = all.made.filter((b) => b.env === env)

  switch (`${method} ${parts[1] ?? ""}`) {
    case "GET ": {
      const answer: ProjectBackups = {
        ready: all.confirmedAt !== null, has_storage: all.storage.connected, plan, problem: "",
        apps: names.map((app) => ({
          app, name: app, paused: plan.paused_apps.includes(app),
          items: (all.items[env]?.[app] ?? []).map((item) => {
            const last = here.find((b) => b.app === app && b.item === item.key)
            return { ...item, last: last ? shown(last) : null }
          }),
        })),
      }
      return ok(answer)
    }
    case "GET history":
      return ok(here.filter((b) => !query("app") || b.app === query("app")).map(shown))
    case "PUT plan": {
      const { time, days_here, days_away, paused_apps = [] } = data as BackupPlan
      if (!/^([01]\d|2[0-3]):[0-5]\d$/.test(time)) return refuse(422, "Enter a time such as 03:00.")
      if (!(days_here >= 1 && days_here <= 7) || !(days_away >= 7 && days_away <= 90)) return refuse(422, "That is too few or too many days.")
      all.plans[env] = { time, days_here, days_away, paused_apps }
      return ok(all.plans[env])
    }
    case "POST ": {
      if (all.confirmedAt === null) return refuse(409, "Backups aren't set up yet. Ask the platform's admin.")
      const made = names.flatMap((app) => (all.items[env]?.[app] ?? []).map((item) => ({
        env, ...backup(`bk-${store.counter++}`, app, item, now, {
          trigger: "manual", ...(!all.storage.connected && { away: false, away_until: null, away_status: "" as const }),
        }),
      })))
      if (made.length === 0) return refuse(409, "There is nothing to back up here: no app has files or a database.")
      all.made.unshift(...made)
      return ok(made.map(shown), 202)
    }
  }
  return refuse(404, "Not found.")
}

function restore(all: SampleBackups, id: string, data: Record<string, unknown>, now: Date): Answer {
  const found = all.made.find((b) => b.id === id)
  if (!found) return refuse(404, "There is no such backup or project.")
  if (String(data.confirm ?? "").trim() !== found.app) return refuse(422, `Type ${found.app} to restore it.`)
  if (found.status !== "ok" || !(found.here || found.away)) return refuse(409, "There is nothing in this backup to restore.")
  all.made.unshift({ ...found, ...backup(`${id}-before-${now.getTime()}`, found.app, { key: found.item, label: found.label, kind: found.kind }, now, { trigger: "before_restore" }) })
  Object.assign(found, { restore_status: "ok", restored_at: now.toISOString() })
  return ok(shown(found), 202)
}

/** `/admin/backups/*`, without those two parts. */
export function adminBackups(store: Store, method: string, parts: string[], data: Record<string, unknown>, now: Date): Answer {
  const { backups: all } = store
  switch (`${method} ${parts.join("/")}`) {
    case "GET ": {
      const own: TeamBackups = {
        team: store.team.name, last_at: all.made.find((b) => b.status === "ok")?.finished_at ?? null,
        failed: 0, late: new Set(all.made.filter((b) => b.away_status === "error").map((b) => b.item)).size,
        here_bytes: 2.1 * GB, away_bytes: 3.4 * GB,
      }
      const answer: AdminBackups = {
        recovery_key_made: all.key !== "" || all.confirmedAt !== null, recovery_key_confirmed_at: all.confirmedAt, storage: all.storage,
        teams: all.made.length ? [...all.otherTeams, own] : [], panel: all.panel, mail: mailServer(all), free_bytes: 72 * GB, keep_free_bytes: 20 * GB,
      }
      return ok(answer)
    }
    case "POST recovery-key":
      if (all.confirmedAt) return refuse(409, "There is a recovery key already. A new one wouldn't open the backups that exist.")
      all.key = "SAMP-LEKE-YDON-TUSE"
      return ok({ key: all.key })
    case "POST recovery-key/confirm":
      if (!all.key || String(data.key ?? "").trim() !== all.key) return refuse(422, "That isn't the recovery key. Look at what you wrote down.")
      Object.assign(all, { key: "", confirmedAt: now.toISOString() })
      return ok({ ok: true, message: "Backups start tonight." })
    case "PUT storage":
      if (data.secret === "wrong") return refuse(409, "Backblaze refused this key.")
      all.storage = {
        connected: true, bucket: String(data.bucket), key_id: String(data.key_id), protected: true, problem: "", checked_at: now.toISOString(),
      }
      return ok(all.storage)
    case "POST panel":
      all.panel.unshift({ ...backup(`bk-${store.counter++}`, "", { key: "panel", kind: "panel", label: "The panel" }, now), trigger: "manual" })
      return ok(all.panel[0], 202)
  }
  if (parts[0] === "mail" && method === "PUT") {
    if (data.every_hours !== 6 && data.every_hours !== 24) return refuse(422, "Choose every 6 hours or once a day.")
    all.mail.every = data.every_hours
    return ok(mailServer(all))
  }
  if (parts[0] === "mail" && method === "POST") {
    if (all.confirmedAt === null) return refuse(409, "Write down the recovery key first.")
    all.mail.made.unshift({ held: heldNow(store), ...backup(`bk-${store.counter++}`, "", MAIL, now, { trigger: "manual", size_bytes: 5.1 * GB }) })
    return ok(mailServer(all).backups[0], 202)
  }
  if (method === "DELETE" && parts.length === 1) {
    all.made = all.made.filter((b) => b.id !== parts[0])
    return ok({ ok: true, message: "It is being deleted. The storage keeps what was deleted for up to 30 more days." }, 202)
  }
  return refuse(404, "Not found.")
}

const mailServer = ({ mail }: SampleBackups): MailServerBackups => ({
  found: true, problem: "", every_hours: mail.every, backups: mail.made.map(({ held: _, ...rest }) => rest),
})

/** As before a platform admin set anything up. */
export function forgetBackups(store: Store): void {
  Object.assign(store.backups, { key: "", confirmedAt: null, storage: NO_STORAGE, made: [], panel: [], mail: { every: 6, made: [], restores: [] } })
}
