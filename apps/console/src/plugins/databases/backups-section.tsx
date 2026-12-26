import { SettingsForm } from "@/components/project/settings-form"
import type { BackupSchedule, ScheduledDatabase } from "@/contract/databases"
import { api } from "@/lib/api-server"
import { asText, formatDay } from "@/lib/format"

import type { ProjectScreenProps } from "../registry"

/** One schedule for every database of the environment. */
export async function BackupsSection({ project }: ProjectScreenProps) {
  const path = `/databases/schedule?${new URLSearchParams({ environment_id: project.environment.id })}`
  const schedule = await api<BackupSchedule>(path)
  return (
    <section>
      <h2 className="mb-[18px] text-base font-semibold">Database backups</h2>
      {schedule.databases.length === 0 ? (
        <p className="text-muted-foreground">No database in this environment yet.</p>
      ) : (
        <>
          {schedule.databases.some((db) => db.supports_backup) && (
            <SettingsForm
              key={path}
              path={path}
              fields={[
                { name: "time", label: "Back up every day at", type: "time" },
                { name: "days", label: "Keep backups for", help: "In days.", type: "number" },
              ]}
              values={asText(schedule)}
            />
          )}
          <ul className="mt-6 max-w-[560px] border-t border-border">
            {schedule.databases.map((db) => (
              <li key={db.id} className="flex items-center gap-3 border-b border-border py-3">
                <span className="mr-auto font-medium">{db.name}</span>
                <span className="text-[13px] text-muted-foreground">{lastBackup(db)}</span>
              </li>
            ))}
          </ul>
        </>
      )}
    </section>
  )
}

function lastBackup(db: ScheduledDatabase): string {
  if (!db.supports_backup) return "Can't be backed up yet"
  if (!db.last_backup_at) return "Not backed up yet"
  if (db.last_status === "error") return `Last backup failed on ${formatDay(db.last_backup_at)}`
  if (db.last_status === "running") return "Backing up now"
  return `Last backed up on ${formatDay(db.last_backup_at)}`
}
