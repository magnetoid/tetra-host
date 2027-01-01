"use client"

import { useState } from "react"

import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Dialog } from "@/components/ui/dialog"
import { Field } from "@/components/ui/field"
import { Input } from "@/components/ui/input"
import { Meter } from "@/components/ui/meter"
import { Select } from "@/components/ui/select"

import { Line, Lines, Part, pretend, Preview } from "./preview"

const SERVERS = [
  { name: "falcon", place: "Falkenstein", about: "16 CPUs, 64 GB. The panel runs here.", use: [["CPU", 38], ["Memory", 71], ["Disk", 92]] as const },
  { name: "heron", place: "Helsinki", about: "8 CPUs, 32 GB", use: [["CPU", 12], ["Memory", 34], ["Disk", 27]] as const },
]
const APPS = [
  { name: "Harbor Cafe, web", on: "falcon", size: "1.1 GB" },
  { name: "Atlas Docs, api", on: "falcon", size: "3.5 GB" },
  { name: "Field Notes, web", on: "heron", size: "154 MB" },
]

export function ServersScreen() {
  const [apps, setApps] = useState(APPS)
  const [moving, setMoving] = useState<(typeof APPS)[number] | null>(null)
  const [adding, setAdding] = useState(false)
  return (
    <Preview title="Servers" text="More than one server, and apps that can move between them.">
      <div><Button variant="primary" onClick={() => setAdding(true)}>Add a server</Button></div>
      {SERVERS.map((server) => {
        const full = server.use.some(([, used]) => used >= 90)
        return (
          <Part
            key={server.name} title={server.name} text={`${server.place}. ${server.about}`}
            action={<Badge tone={full ? "warn" : "ok"}>{full ? "Disk almost full" : "All well"}</Badge>}
          >
            <dl className="grid gap-x-8 gap-y-3 sm:grid-cols-3">
              {server.use.map(([what, used]) => (
                <div key={what}>
                  <dt className="text-[13px] text-muted-foreground">{what}</dt>
                  <dd><span className="tabular-nums">{used}%</span><Meter label={`${what} of ${server.name}`} used={used} of={100} className="mt-1.5" /></dd>
                </div>
              ))}
            </dl>
          </Part>
        )
      })}
      <Part title="Where apps run">
        <Lines label="Where apps run">
          {apps.map((app) => (
            <Line key={app.name} title={app.name} about={`On ${app.on}, ${app.size} of data`}>
              <Button aria-label={`Move ${app.name}`} onClick={() => setMoving(app)}>Move</Button>
            </Line>
          ))}
        </Lines>
      </Part>
      {moving && (
        <MoveApp
          app={moving} onClose={() => setMoving(null)}
          onMove={(to) => { setApps(apps.map((a) => (a.name === moving.name ? { ...a, on: to } : a))); setMoving(null); pretend("the app didn't move.") }}
        />
      )}
      <Dialog
        open={adding} onClose={() => setAdding(false)} title="Add a server" text="It needs Docker and a way in with an SSH key. The panel checks both first."
        footer={<><Button onClick={() => setAdding(false)}>Cancel</Button><Button variant="primary" onClick={() => { setAdding(false); pretend("no server was added.") }}>Check and add</Button></>}
      >
        <div className="mt-[18px] grid gap-[18px]">
          <Field label="Name"><Input autoComplete="off" placeholder="heron" /></Field>
          <Field label="Address"><Input autoComplete="off" placeholder="203.0.113.40" /></Field>
        </div>
      </Dialog>
    </Preview>
  )
}

function MoveApp({ app, onMove, onClose }: { app: (typeof APPS)[number]; onMove: (to: string) => void; onClose: () => void }) {
  const others = SERVERS.filter((server) => server.name !== app.on)
  const [to, setTo] = useState(others[0].name)
  return (
    <Dialog
      open onClose={onClose} title={`Move ${app.name}`} text={`Its ${app.size} of data is copied first. Visitors wait only for the last changes, usually less than a minute.`}
      footer={<><Button onClick={onClose}>Cancel</Button><Button variant="primary" onClick={() => onMove(to)}>Move it</Button></>}
    >
      <Field label="To" className="mt-[18px]"><Select value={to} onChange={(event) => setTo(event.target.value)}>{others.map(({ name, place }) => <option key={name} value={name}>{`${name}, ${place}`}</option>)}</Select></Field>
    </Dialog>
  )
}
