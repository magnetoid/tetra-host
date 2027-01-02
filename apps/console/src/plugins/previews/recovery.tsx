"use client"

import { useState } from "react"

import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Card } from "@/components/ui/card"
import { Field } from "@/components/ui/field"
import { Input } from "@/components/ui/input"
import { Select } from "@/components/ui/select"
import { Cell, Row, Table } from "@/components/ui/table"
import { Totals } from "@/components/ui/totals"

import { Line, Lines, Part, pretend, Preview, PreviewDialog } from "./preview"

const TRIALS = [
  { what: "shop-db", kind: "Database", when: "1 December, 03:10", took: "2 minutes", ok: true, found: "All 48 tables, 1.2 GB" },
  { what: "Harbor Cafe, web", kind: "App", when: "1 December, 03:14", took: "4 minutes", ok: true, found: "Started and answered" },
  { what: "harborcafe.example", kind: "Mail", when: "1 December, 03:21", took: "6 minutes", ok: true, found: "4 mailboxes, 9,310 messages" },
  { what: "Old Journal, uploads", kind: "Files", when: "1 December, 03:30", took: "1 minute", ok: false, found: "3 files in the copy can't be read" },
]
const DAYS = ["today", "yesterday", "2 days ago", "3 days ago", "4 days ago", "5 days ago", "6 days ago"]
const DATABASES = ["shop-db", "atlas-search", "journal-db"]

export function RecoveryScreen() {
  const [database, setDatabase] = useState(DATABASES[0])
  const [day, setDay] = useState("yesterday")
  const [time, setTime] = useState("14:32")
  const [asking, setAsking] = useState(false)
  return (
    <Preview title="Recovery" text="Proof that backups come back, and the way back when something is lost.">
      <Card aria-label="In short">
        <Totals label="Recovery in short" values={[["Came back in the last trial", "3 of 4"], ["At most lost", "5 min"], ["Whole server back in", "about 2 h"], ["Copies off the server", "30 days"]]} />
      </Card>

      <section aria-labelledby="trials">
        <div className="mb-3 flex flex-wrap items-center justify-between gap-3">
          <div>
            <h3 id="trials" className="font-semibold">Restore trials</h3>
            <p className="text-[13px] text-muted-foreground">Every month each backup is restored beside the real one, checked and removed again.</p>
          </div>
          <Button onClick={() => pretend("no trial was started.")}>Try now</Button>
        </div>
        <Table label="Restore trials" columns={["What", "When", "Result"]}>
          {TRIALS.map((trial) => (
            <Row key={trial.what}>
              <Cell className="basis-full">
                <span className="block font-medium">{trial.what}</span>
                <span className="text-[13px] text-muted-foreground">{trial.kind}</span>
              </Cell>
              <Cell>{trial.when}<span className="block text-[13px] text-muted-foreground">Took {trial.took}</span></Cell>
              <Cell>
                <Badge tone={trial.ok ? "ok" : "error"}>{trial.ok ? "Came back" : "Needs a look"}</Badge>
                <span className="mt-1 block text-[13px] text-muted-foreground">{trial.found}</span>
              </Cell>
            </Row>
          ))}
        </Table>
      </section>

      <Part title="Bring a database back to a minute" text="Any moment of the last 7 days. It becomes a new database, so the one you use stays as it is.">
        <form noValidate onSubmit={(event) => { event.preventDefault(); setAsking(true) }} className="flex flex-wrap items-end gap-4">
          <Field label="Database"><Select value={database} onChange={(event) => setDatabase(event.target.value)}>{DATABASES.map((name) => <option key={name}>{name}</option>)}</Select></Field>
          <Field label="Day"><Select value={day} onChange={(event) => setDay(event.target.value)}>{DAYS.map((d) => <option key={d} value={d}>{d[0].toUpperCase() + d.slice(1)}</option>)}</Select></Field>
          <Field label="Time"><Input type="time" value={time} onChange={(event) => setTime(event.target.value)} /></Field>
          <Button type="submit" variant="primary" disabled={!time}>Bring it back</Button>
        </form>
      </Part>

      <Part title="If the whole server is lost" text="The same steps are in the recovery kit, which opens without the panel.">
        <Lines label="Steps when the server is lost">
          <Line title="1. Start an empty server" about="Any provider, with at least 4 CPUs and 16 GB of memory." />
          <Line title="2. Run one command with your recovery key" about="It brings back the panel first, then apps, databases and mail." />
          <Line title="3. Point your domains to it" about="Where the DNS is kept here, the panel does it by itself." />
        </Lines>
        <Button className="mt-5" onClick={() => pretend("there is no kit to download yet.")}>Download the recovery kit</Button>
      </Part>

      <PreviewDialog
        role="alertdialog" open={asking} title={`Bring ${database} back?`} text={`A new database, ${database}-restored, gets what was in it ${day} at ${time}. Nothing that runs now changes.`}
        confirm="Bring it back" onClose={() => setAsking(false)}
        onConfirm={() => { setAsking(false); pretend("no database was made.") }}
      />
    </Preview>
  )
}
