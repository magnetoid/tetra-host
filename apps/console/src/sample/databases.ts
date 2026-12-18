import type { BackupSchedule } from "@/contract/databases"

import { ok, refuse, type Answer } from "./answer"
import type { Store, StoredProject } from "./store"

/** `/databases/*`. An environment's id is `project:environment` here. */
export function databases(store: Store, method: string, parts: string[], query: (name: string) => string | null, data: Record<string, unknown>): Answer {
  if (parts[1] === "schedule" && parts.length === 2 && (method === "GET" || method === "PATCH")) {
    const [slug, env] = (query("environment_id") ?? "").split(":")
    const project = store.projects.find((p) => p.slug === slug)
    if (!project || !project.environments.some((e) => e.slug === env)) return refuse(404, "Environment not found.")
    if (method === "PATCH") {
      const days = data.days === undefined ? undefined : Number(data.days)
      const time = data.time === undefined ? undefined : String(data.time)
      if (days !== undefined && !(Number.isInteger(days) && days >= 1 && days <= 90)) return refuse(422, "Keep backups for 1 to 90 days.")
      if (time !== undefined && !/^([01]\d|2[0-3]):[0-5]\d$/.test(time)) return refuse(422, "Enter a time such as 03:00.")
      const now = project.settings.backups ?? { time: "03:00", days: "7" }
      project.settings.backups = { time: time ?? now.time, days: String(days ?? now.days) }
    }
    return ok(schedule(project, env))
  }
  return refuse(404, "Not found.")
}

function schedule(project: StoredProject, env: string): BackupSchedule {
  const saved = project.settings.backups ?? { time: "03:00", days: "7" }
  return {
    time: saved.time,
    days: Number(saved.days),
    databases: project.services
      .filter((s) => s.kind === "database" && s.env === env)
      .map((s) => ({ id: s.id, name: s.name, supports_backup: true, last_backup_at: null, last_status: "" })),
  }
}
