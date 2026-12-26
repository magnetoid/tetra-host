import Link from "next/link"

import { Cell, Row, Table } from "@/components/ui/table"
import type { BackupItem, ProjectBackups } from "@/contract/backups"
import { api } from "@/lib/api-server"
import { getCapabilities } from "@/lib/capabilities"
import { appLink } from "@/lib/project-link"

import type { ProjectScreenProps } from "../registry"
import { BackUpNow } from "./back-up-now"
import { NotSetUp, Phone, Section, Warnings } from "./parts"
import { PlanForm } from "./plan-form"
import { awayOf, planInWords, whenOf, worstOf } from "./words"

/** One schedule for the apps of an environment, and how each app stands. */
export async function BackupsSection({ project }: ProjectScreenProps) {
  const env = new URLSearchParams({ environment_id: project.environment.id })
  const [seen, { person }] = await Promise.all([
    api<ProjectBackups>(`/backups?${env}`), getCapabilities(),
  ])
  const canChange = person.role !== "member"
  const last = seen.apps.flatMap((app) => app.items.flatMap((item) => item.last ?? []))
  if (!seen.ready) return <NotSetUp role={person.role} />
  return (
    <Section>
      <p className="mb-5 max-w-[640px] text-muted-foreground">
        {`The files and databases of this environment's apps, copied every day${seen.has_storage
          ? " on this server and off it."
          : ". No storage off the server is connected yet, so the copies are only on this server and are lost together with it."}`}
      </p>
      {canChange ? (
        <PlanForm environment={project.environment.id} plan={seen.plan} apps={seen.apps} hasStorage={seen.has_storage} />
      ) : (
        <p>{planInWords(seen.plan, seen.has_storage)}</p>
      )}
      <div className="mt-8">
        {seen.problem && <p role="status" className="mb-3 text-status-warn">{seen.problem}</p>}
        {seen.apps.every((app) => app.items.length === 0) ? (
          <p className="text-muted-foreground">No app here keeps files or a database of its own, so there is nothing to back up.</p>
        ) : (
          <>
            <Table label="Apps and their backups" columns={["App", "Last backup", "Here", "Off the server"]}>
              {seen.apps.map((app) => {
                // Its page goes by the name that the project knows it by.
                const name = project.services.find((s) => s.ref === app.app)?.name ?? app.name
                return (
                  <AppRow
                    key={app.app} name={name} items={app.items}
                    href={appLink(project.slug, name, "settings/backups", { env: project.environment.slug })}
                  />
                )
              })}
            </Table>
            <BackUpNow environment={project.environment.id} backups={last} canChange={canChange} />
          </>
        )}
      </div>
    </Section>
  )
}

/** An app is as good as the item that went worst: failed, never copied, under way, then the oldest. */
function AppRow({ name, items, href }: { name: string; items: BackupItem[]; href: string }) {
  const worst = worstOf(items)
  const missing = items.map((item) => item.last).filter((last) => !last?.away)
  const away = missing.length === 0 ? worst : missing.find((last) => last?.away_status === "error") ?? missing[0]
  return (
    <Row>
      <Cell className="basis-full">
        <Link href={href} className="font-medium text-link hover:underline">{name}</Link>
        <Warnings items={items} />
      </Cell>
      {items.length === 0 ? <><Cell className="text-muted-foreground">Nothing to back up</Cell><Cell /><Cell /></> : (
        <>
          <Cell className={worst?.status === "error" ? "text-status-err" : undefined}>{whenOf(worst)}</Cell>
          <Cell><Phone>Here: </Phone>{items.every((item) => item.last?.here) ? "Yes" : "No"}</Cell>
          <Cell className={away?.away_status === "error" ? "text-status-err" : undefined}>
            <Phone>Off the server: </Phone>{awayOf(away)}
          </Cell>
        </>
      )}
    </Row>
  )
}
