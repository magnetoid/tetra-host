import Link from "next/link"

import { Cell, Row, Table } from "@/components/ui/table"
import type { Backup, BackupItem, ProjectBackups } from "@/contract/backups"
import { api } from "@/lib/api-server"
import { getCapabilities } from "@/lib/capabilities"
import { projectLink } from "@/lib/project-link"

import type { AppScreenProps } from "../registry"
import { BackUpNow } from "./back-up-now"
import { BackupHistory } from "./backup-history"
import { NotSetUp, Phone, Section, Warnings } from "./parts"
import { awayOf, hereOf, planInWords, whenOf } from "./words"

/** What one app has to back up, and every backup of it. The schedule is the project's. */
export async function AppBackups({ project, service }: AppScreenProps) {
  const { id: environment, slug: env } = project.environment
  const [seen, history, { person }] = await Promise.all([
    api<ProjectBackups>(`/backups?${new URLSearchParams({ environment_id: environment })}`),
    api<Backup[]>(`/backups/history?${new URLSearchParams({ environment_id: environment, app: service.ref })}`),
    getCapabilities(),
  ])
  if (!seen.ready) return <NotSetUp role={person.role} />
  const canChange = person.role !== "member"
  const items = seen.apps.find((app) => app.app === service.ref)?.items ?? []
  return (
    <Section>
      {seen.problem && <p role="status" className="mb-3 text-status-warn">{seen.problem}</p>}
      {items.length === 0 ? (
        <p className="text-muted-foreground">
          {`${service.name} keeps no files or database of its own, so there is nothing to back up.`}
        </p>
      ) : (
        <>
          <p className="mb-5 max-w-[640px] text-muted-foreground">
            {planInWords(seen.plan, seen.has_storage)}
            {canChange && (
              <>
                {" "}
                <Link href={projectLink(project.slug, "settings/backups", { env })} className="text-link hover:underline">
                  Change the schedule
                </Link>
              </>
            )}
          </p>
          <Table label="What is backed up" columns={["What is backed up", "Last backup", "Here", "Off the server"]}>
            {items.map((item) => <ItemRow key={item.key} item={item} />)}
          </Table>
          <BackUpNow environment={environment} backups={history} canChange={canChange} />
        </>
      )}
      {(items.length > 0 || history.length > 0) && <BackupHistory backups={history} canChange={canChange} />}
    </Section>
  )
}

function ItemRow({ item }: { item: BackupItem }) {
  const { last } = item
  return (
    <Row>
      <Cell className="basis-full">
        <span className="font-medium">{item.label}</span>
        <Warnings items={[item]} />
      </Cell>
      <Cell className={last?.status === "error" ? "text-status-err" : undefined}>{whenOf(last)}</Cell>
      <Cell><Phone>Here: </Phone>{hereOf(last)}</Cell>
      <Cell className={last?.away_status === "error" ? "text-status-err" : undefined}>
        <Phone>Off the server: </Phone>{awayOf(last)}
      </Cell>
    </Row>
  )
}
