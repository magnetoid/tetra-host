import { Badge } from "@/components/ui/badge"
import { Card } from "@/components/ui/card"
import { Cell, Row, Table } from "@/components/ui/table"
import type { AdminBackups, TeamBackups } from "@/contract/backups"
import { api } from "@/lib/api-server"
import { formatDay, formatDayTime, formatSize } from "@/lib/format"

import { MailBackup } from "./mail-backup"
import { PanelBackup } from "./panel-backup"
import { SetupKey } from "./setup-key"
import { StorageForm } from "./storage-form"

/** For platform admins: setting backups up, and whether every team's work. */
export async function AdminScreen() {
  const seen = await api<AdminBackups>("/admin/backups")
  const confirmed = seen.recovery_key_confirmed_at
  const { storage } = seen
  return (
    <section className="grid gap-5">
      <div>
        <h2 className="mb-1.5 text-base font-semibold">Backups</h2>
        <p className="max-w-[640px] text-muted-foreground">
          Every team's files and databases and the panel itself are copied each night, and mail more often. Everything is
          encrypted before it is written.
        </p>
        {!confirmed ? (
          <p className="mt-2 font-medium text-status-err">Nothing is protected yet: no app, no mail and not the panel.</p>
        ) : !storage.connected && (
          <p className="mt-2 font-medium text-status-err">Everything is lost together with this server until a storage is connected.</p>
        )}
      </div>

      <Card aria-labelledby="recovery-key">
        <h3 id="recovery-key" className="mb-1.5 font-semibold">1. Recovery key</h3>
        {confirmed ? (
          <p className="text-muted-foreground">
            {`Confirmed on ${formatDay(confirmed)}. Keep it outside this server. If the server and the key are both lost, nobody can open the backups.`}
          </p>
        ) : (
          <SetupKey made={seen.recovery_key_made} />
        )}
      </Card>

      <Card aria-labelledby="storage">
        <div className="mb-1.5 flex flex-wrap items-center gap-2">
          <h3 id="storage" className="font-semibold">2. Storage off the server</h3>
          {storage.connected && (
            storage.protected ? <Badge tone="ok">Protected for 30 days</Badge> : <Badge tone="error">Not protected</Badge>
          )}
        </div>
        {!confirmed ? (
          <p className="text-muted-foreground">Confirm the recovery key first.</p>
        ) : (
          <>
            {storage.problem && <p role="status" className="mb-3 text-status-err wrap-anywhere">{storage.problem}</p>}
            <p className="mb-4 max-w-[640px] text-muted-foreground">
              {storage.connected
                ? `Backups are copied to ${storage.bucket} at Backblaze B2.${storage.checked_at ? ` Checked on ${formatDayTime(storage.checked_at)}.` : ""}`
                : "Make a private bucket at Backblaze B2, and a key for that bucket alone that can't delete files."}
            </p>
            <StorageForm connected={storage.connected} bucket={storage.bucket} />
          </>
        )}
      </Card>

      {confirmed && (
        <>
          <PanelBackup backups={seen.panel} />
          <MailBackup mail={seen.mail} />
          <div>
            <h3 className="mb-3 font-semibold">Teams</h3>
            {seen.teams.length === 0 ? (
              <p className="text-muted-foreground">No team has a backup yet. The first ones are made tonight.</p>
            ) : (
              <Table label="Teams' backups" columns={["Team", "Last good backup", "State", "On this server", "Off the server"]}>
                {seen.teams.map((team, i) => <TeamRow key={`${team.team} ${i}`} team={team} />)}
              </Table>
            )}
            <p className={seen.free_bytes < seen.keep_free_bytes ? "mt-3 text-status-err" : "mt-3 text-muted-foreground"}>
              {seen.free_bytes < seen.keep_free_bytes
                ? `Only ${formatSize(seen.free_bytes)} is free on this server, so new backups aren't kept here.`
                : `${formatSize(seen.free_bytes)} is free on this server.`}
            </p>
          </div>
        </>
      )}
    </section>
  )
}

function TeamRow({ team }: { team: TeamBackups }) {
  return (
    <Row>
      <Cell className="basis-full font-medium">{team.team}</Cell>
      <Cell>{team.last_at ? formatDayTime(team.last_at) : "None"}</Cell>
      <Cell>
        <span className="flex flex-wrap gap-1.5">
          {team.failed > 0 && <Badge tone="error">{`${team.failed} failed`}</Badge>}
          {team.late > 0 && <Badge tone="warn">{`${team.late} not copied off the server`}</Badge>}
          {team.failed + team.late === 0 && <Badge tone="ok">Good</Badge>}
        </span>
      </Cell>
      <Cell className="tabular-nums"><Phone>Here: </Phone>{sizeOf(team.here_bytes)}</Cell>
      <Cell className="tabular-nums"><Phone>Off the server: </Phone>{sizeOf(team.away_bytes)}</Cell>
    </Row>
  )
}

const sizeOf = (bytes: number) => (bytes ? formatSize(bytes) : "Nothing")

function Phone({ children }: { children: string }) {
  return <span aria-hidden="true" className="text-muted-foreground @2xl:hidden">{children}</span>
}
