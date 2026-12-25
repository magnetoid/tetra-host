import Link from "next/link"

import { Cell, Row, Table } from "@/components/ui/table"
import type { Backup, BackupItem, BackupPlan, ProjectBackups } from "@/contract/backups"
import { api } from "@/lib/api-server"
import { getCapabilities } from "@/lib/capabilities"

import type { ProjectScreenProps } from "../registry"
import { BackupHistory } from "./backup-history"
import { PlanForm } from "./plan-form"
import { awayOf, hereOf, whenOf } from "./words"

/** One schedule for the apps of an environment, what each has, and every backup of it. */
export async function BackupsSection({ project }: ProjectScreenProps) {
  const env = new URLSearchParams({ environment_id: project.environment.id })
  const [seen, history, { person }] = await Promise.all([
    api<ProjectBackups>(`/backups?${env}`), api<Backup[]>(`/backups/history?${env}`), getCapabilities(),
  ])
  const canChange = person.role !== "member"
  const items = seen.apps.flatMap((app) => app.items.map((item) => ({ ...item, app: app.name })))

  if (!seen.ready) {
    return (
      <Section>
        {person.role === "platform_admin" ? (
          <p className="text-muted-foreground">
            Backups aren't set up yet. <Link href="/admin/backups" className="text-link underline">Set them up in Platform admin</Link>.
          </p>
        ) : (
          <p className="text-muted-foreground">Backups aren't set up yet. Ask the platform's admin.</p>
        )}
      </Section>
    )
  }
  return (
    <Section>
      <p className="mb-5 max-w-[640px] text-muted-foreground">
        {`The files and databases of this environment's apps, copied every day${seen.has_storage
          ? " on this server and off it."
          : ". No storage off the server is connected yet, so the copies are only on this server."}`}
      </p>
      {canChange ? (
        <PlanForm environment={project.environment.id} plan={seen.plan} apps={seen.apps} hasStorage={seen.has_storage} />
      ) : (
        <p>{planInWords(seen.plan, seen.has_storage)}</p>
      )}
      <div className="mt-8">
        {seen.problem && <p role="status" className="mb-3 text-status-warn">{seen.problem}</p>}
        {items.length === 0 ? (
          <p className="text-muted-foreground">No app here keeps files or a database of its own, so there is nothing to back up.</p>
        ) : (
          <Table label="What is backed up" columns={["What is backed up", "Last backup", "Here", "Off the server"]}>
            {items.map((item) => <ItemRow key={`${item.app} ${item.key}`} item={item} named={seen.apps.length > 1} />)}
          </Table>
        )}
      </div>
      {items.length > 0 && <BackupHistory environment={project.environment.id} backups={history} canChange={canChange} />}
    </Section>
  )
}

function Section({ children }: { children: React.ReactNode }) {
  return (
    <section>
      <h2 className="mb-1.5 text-base font-semibold">Backups</h2>
      {children}
    </section>
  )
}

function planInWords({ time, days_here, days_away }: BackupPlan, hasStorage: boolean): string {
  const away = hasStorage ? ` and ${days_away} days off it` : ""
  return `Every day at ${time} UTC, kept ${days_here} days on this server${away}.`
}

function ItemRow({ item, named }: { item: BackupItem & { app: string }; named: boolean }) {
  const { last } = item
  return (
    <Row>
      <Cell className="basis-full">
        <span className="font-medium">{item.label}</span>
        {named && <span className="text-muted-foreground">{` of ${item.app}`}</span>}
        {last?.note && <span className="block text-[13px] text-status-warn">{last.note}</span>}
        {last?.suspicious && (
          <span className="block text-[13px] text-status-warn">Check this: it is much smaller than the one before.</span>
        )}
      </Cell>
      <Cell className={last?.status === "error" ? "text-status-err" : undefined}>{whenOf(last)}</Cell>
      <Cell><Phone>Here: </Phone>{hereOf(last)}</Cell>
      <Cell className={last?.away_status === "error" ? "text-status-err" : undefined}>
        <Phone>Off the server: </Phone>{awayOf(last)}
      </Cell>
    </Row>
  )
}

/** Where the columns have no titles to see. A screen reader says the title anyway. */
function Phone({ children }: { children: string }) {
  return <span aria-hidden="true" className="text-muted-foreground @2xl:hidden">{children}</span>
}
