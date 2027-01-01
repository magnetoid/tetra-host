"use client"

import { useState } from "react"

import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Card } from "@/components/ui/card"
import { Dialog } from "@/components/ui/dialog"
import { Field } from "@/components/ui/field"
import { Input } from "@/components/ui/input"
import { Select } from "@/components/ui/select"
import { Textarea } from "@/components/ui/textarea"
import { Totals } from "@/components/ui/totals"
import { cn } from "@/lib/cn"

import { Line, Lines, Part, pretend, Preview } from "./preview"

const DAYS = 30
/** `broken` are days counted back from today, with the minutes that each took. */
const SERVICES: { name: string; up: string; broken: Record<number, number> }[] = [
  { name: "Sites and apps", up: "99.98%", broken: { 11: 9 } },
  { name: "Mail", up: "99.91%", broken: { 4: 12, 19: 27 } },
  { name: "DNS", up: "100%", broken: {} },
  { name: "This panel", up: "99.95%", broken: { 11: 22 } },
]
const INCIDENTS = [
  { title: "Mail arrived late", about: "25 February, 12 minutes. A filter was restarted and mail waited. None was lost.", state: "Solved" },
  { title: "The panel didn't answer", about: "18 February, 22 minutes. The disk was full. Sites were down for the first 9 of them.", state: "Solved" },
  { title: "Mail couldn't be sent", about: "10 February, 27 minutes. Another provider refused our address. It was taken off their list.", state: "Solved" },
]

function Days({ name, broken }: { name: string; broken: Record<number, number> }) {
  const bad = Object.entries(broken)
  const said = bad.length === 0 ? "no interruptions" : bad.map(([ago, minutes]) => `${minutes} minutes ${ago} days ago`).join(", ")
  return (
    <div role="img" aria-label={`${name}, last ${DAYS} days: ${said}`} className="flex h-7 w-full gap-[2px]">
      {Array.from({ length: DAYS }, (_, i) => DAYS - 1 - i).map((ago) => (
        // A day with an interruption is also shorter, so it isn't told by its colour alone.
        <span key={ago} className={cn("min-w-0 flex-1 self-end rounded-[2px]", broken[ago] ? "h-1/2 bg-status-warn" : "h-full bg-status-ok")} />
      ))}
    </div>
  )
}

export function AvailabilityScreen() {
  const [writing, setWriting] = useState(false)
  return (
    <Preview title="Availability" text="What you promised, what really happened, and what your customers are told.">
      <Card aria-label="In short">
        <Totals label="Availability in short" values={[["Promised", "99.9%"], ["Last 30 days", "99.96%"], ["Down in that time", "17 min"], ["Still allowed", "26 min"]]} />
      </Card>
      <Part title="Last 30 days" text="A short bar is a day with an interruption.">
        <ul aria-label="Services" className="grid gap-5">
          {SERVICES.map((service) => (
            <li key={service.name}>
              <div className="mb-1.5 flex justify-between gap-4"><span className="font-medium">{service.name}</span><span className="tabular-nums">{service.up}</span></div>
              <Days name={service.name} broken={service.broken} />
            </li>
          ))}
        </ul>
        <div aria-hidden="true" className="mt-2 flex justify-between text-[13px] text-muted-foreground"><span>30 days ago</span><span>Today</span></div>
      </Part>
      <Part title="Interruptions" action={<Button onClick={() => setWriting(true)}>Tell customers</Button>}>
        <Lines label="Interruptions">
          {INCIDENTS.map(({ title, about, state }) => <Line key={title} title={title} about={about}><Badge tone="ok">{state}</Badge></Line>)}
        </Lines>
      </Part>
      <Part title="What you promise" text="Shown on the public status page and counted each month.">
        <div className="flex flex-wrap items-end gap-4">
          <Field label="Availability"><Select defaultValue="99.9"><option value="99.5">99.5%</option><option value="99.9">99.9%</option><option value="99.95">99.95%</option></Select></Field>
          <Field label="First answer from support"><Select defaultValue="4"><option value="1">1 hour</option><option value="4">4 hours</option><option value="24">1 day</option></Select></Field>
          <Button variant="primary" onClick={() => pretend("nothing was promised to anybody.")}>Save promise</Button>
        </div>
      </Part>
      <Dialog
        open={writing} onClose={() => setWriting(false)} title="Tell customers" text="It goes on the status page, and by email to those who asked for it."
        footer={<><Button onClick={() => setWriting(false)}>Cancel</Button><Button variant="primary" onClick={() => { setWriting(false); pretend("nobody was told.") }}>Publish</Button></>}
      >
        <div className="mt-[18px] grid gap-[18px]">
          <Field label="What is going on"><Input autoComplete="off" placeholder="Mail arrives late" /></Field>
          <Field label="What is affected"><Select>{SERVICES.map(({ name }) => <option key={name}>{name}</option>)}</Select></Field>
          <Field label="Details"><Textarea rows={4} /></Field>
        </div>
      </Dialog>
    </Preview>
  )
}
