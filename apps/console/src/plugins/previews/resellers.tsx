"use client"

import { useState } from "react"

import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Dialog } from "@/components/ui/dialog"
import { Field } from "@/components/ui/field"
import { Input } from "@/components/ui/input"
import { InputGroup } from "@/components/ui/input-group"
import { Meter } from "@/components/ui/meter"
import { Cell, Row, Table } from "@/components/ui/table"

import { Line, Lines, Part, pretend, Preview } from "./preview"

const RESELLERS = [
  { name: "Brightside Hosting", address: "panel.brightside.example", customers: 42, apps: 118, room: 64, active: true },
  { name: "Lakeview Web", address: "host.lakeview.example", customers: 9, apps: 21, room: 93, active: true },
  { name: "Old Town Media", address: "No address yet", customers: 0, apps: 0, room: 0, active: false },
]
const CUSTOMERS: Record<string, [name: string, about: string][]> = {
  "Brightside Hosting": [["Corner Bakery", "3 apps, 8 mailboxes"], ["Green Dental", "1 app, 12 mailboxes"], ["Riverside School", "5 apps, 60 mailboxes"]],
  "Lakeview Web": [["Lake House Rentals", "2 apps, 4 mailboxes"], ["North Pier Cafe", "1 app, 2 mailboxes"]],
  "Old Town Media": [],
}

export function ResellersScreen() {
  const [open, setOpen] = useState(RESELLERS[0].name)
  const [adding, setAdding] = useState(false)
  return (
    <Preview title="Resellers" text="Hosting companies that sell this panel to their own customers, under their own name.">
      <div><Button variant="primary" onClick={() => setAdding(true)}>Add a reseller</Button></div>
      <Table label="Resellers" columns={["Reseller", "Customers", "Apps", "Used of their share"]}>
        {RESELLERS.map((reseller) => (
          <Row key={reseller.name}>
            <Cell className="basis-full">
              <Button variant="link" aria-pressed={open === reseller.name} onClick={() => setOpen(reseller.name)}>{reseller.name}</Button>
              <span className="block text-[13px] text-muted-foreground">{reseller.address}</span>
            </Cell>
            <Cell className="tabular-nums">{reseller.customers}<span className="@2xl:sr-only"> customers</span></Cell>
            <Cell className="tabular-nums">{reseller.apps}<span className="@2xl:sr-only"> apps</span></Cell>
            <Cell className="basis-40">
              {reseller.active ? (
                <><span className="tabular-nums">{reseller.room}%</span><Meter label={`Used by ${reseller.name}`} used={reseller.room} of={100} className="mt-1.5" /></>
              ) : <Badge>Invited</Badge>}
            </Cell>
          </Row>
        ))}
      </Table>
      <Part title={`Customers of ${open}`} text="You see that they exist and what they use. Their projects stay between them and the reseller.">
        {CUSTOMERS[open].length === 0 ? <p className="text-muted-foreground">None yet.</p> : (
          <Lines label={`Customers of ${open}`}>{CUSTOMERS[open].map(([name, about]) => <Line key={name} title={name} about={about} />)}</Lines>
        )}
      </Part>
      <Dialog
        open={adding} onClose={() => setAdding(false)} title="Add a reseller" text="They make plans and accounts of their own, within the share you give them."
        footer={<><Button onClick={() => setAdding(false)}>Cancel</Button><Button variant="primary" onClick={() => { setAdding(false); pretend("nobody was invited.") }}>Invite</Button></>}
      >
        <div className="mt-[18px] grid gap-[18px]">
          <Field label="Company"><Input autoComplete="off" /></Field>
          <Field label="Email of the owner"><Input type="email" autoComplete="off" /></Field>
          <div className="grid gap-4 sm:grid-cols-2">
            <Field label="Memory"><InputGroup end="GB"><Input inputMode="numeric" defaultValue="32" autoComplete="off" /></InputGroup></Field>
            <Field label="Disk"><InputGroup end="GB"><Input inputMode="numeric" defaultValue="400" autoComplete="off" /></InputGroup></Field>
          </div>
        </div>
      </Dialog>
    </Preview>
  )
}
