"use client"

import { useState } from "react"

import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Radio, RadioGroup } from "@/components/ui/choice"
import { Dialog } from "@/components/ui/dialog"
import { Field } from "@/components/ui/field"
import { Input } from "@/components/ui/input"
import { Cell, Row, Table } from "@/components/ui/table"
import { Textarea } from "@/components/ui/textarea"
import { Totals } from "@/components/ui/totals"

import { Part, pretend, Preview } from "./preview"

const PLANS = [
  { key: "starter", name: "Starter", price: 19, about: "3 apps, 2 GB of memory, 10 mailboxes" },
  { key: "studio", name: "Studio", price: 59, about: "15 apps, 12 GB of memory, 25 mailboxes" },
  { key: "business", name: "Business", price: 149, about: "50 apps, 48 GB of memory, 200 mailboxes" },
]
const INVOICES = [
  { number: "2027-0031", day: "1 March 2027", amount: "€66.40", paid: false },
  { number: "2027-0017", day: "1 February 2027", amount: "€59.00", paid: true },
  { number: "2027-0004", day: "1 January 2027", amount: "€61.20", paid: true },
]

export function BillingScreen() {
  const [plan, setPlan] = useState("studio")
  const [choosing, setChoosing] = useState(false)
  const now = PLANS.find(({ key }) => key === plan)!
  return (
    <Preview title="Billing" text="Your plan, what is added to it, and every invoice.">
      <Part title={`${now.name} plan`} text={now.about} action={<Button onClick={() => setChoosing(true)}>Change plan</Button>}>
        <Totals label="This month" values={[["Plan", `€${now.price}.00`], ["Over the plan", "€7.40"], ["Next invoice", "1 April"], ["So far", `€${(now.price + 7.4).toFixed(2)}`]]} />
        <p className="mt-4 text-[13px] text-muted-foreground">Over the plan: 37 GB of traffic at €0.20.</p>
      </Part>
      <Part title="How you pay" text="Cards are kept by the payment company, never by this panel." action={<Button onClick={() => pretend("no payment company is connected.")}>Change card</Button>}>
        <p>Card ending in 4242, until 08/29</p>
      </Part>
      <Table label="Invoices" columns={["Invoice", "Amount", "State", "File"]}>
        {INVOICES.map((invoice) => (
          <Row key={invoice.number}>
            <Cell className="basis-full"><span className="block font-medium">{invoice.number}</span><span className="text-[13px] text-muted-foreground">{invoice.day}</span></Cell>
            <Cell className="tabular-nums">{invoice.amount}</Cell>
            <Cell><Badge tone={invoice.paid ? "ok" : "warn"}>{invoice.paid ? "Paid" : "Due 15 March"}</Badge></Cell>
            <Cell><Button variant="link" aria-label={`Download invoice ${invoice.number}`} onClick={() => pretend("there is no invoice to download.")}>Download</Button></Cell>
          </Row>
        ))}
      </Table>
      <Part title="On the invoice">
        <div className="grid max-w-[560px] gap-[18px]">
          <Field label="Company"><Input defaultValue="Northlight Studio" autoComplete="off" /></Field>
          <Field label="VAT number" optional><Input autoComplete="off" /></Field>
          <Field label="Address"><Textarea rows={3} autoComplete="off" /></Field>
          <div><Button variant="primary" onClick={() => pretend("these details weren't kept.")}>Save details</Button></div>
        </div>
      </Part>
      {choosing && (
        <ChangePlan plan={plan} onClose={() => setChoosing(false)} onChange={(next) => { setPlan(next); setChoosing(false); pretend("your plan is the same.") }} />
      )}
    </Preview>
  )
}

function ChangePlan({ plan, onChange, onClose }: { plan: string; onChange: (plan: string) => void; onClose: () => void }) {
  const [next, setNext] = useState(plan)
  return (
    <Dialog
      open onClose={onClose} title="Change plan" text="It counts at once. What is left of this month is taken off the next invoice."
      footer={<><Button onClick={onClose}>Cancel</Button><Button variant="primary" disabled={next === plan} onClick={() => onChange(next)}>Change plan</Button></>}
    >
      <RadioGroup legend="Plan" value={next} onChange={setNext} className="mt-[18px]">
        {PLANS.map(({ key, name, price, about }) => <Radio key={key} value={key} label={`${name}, €${price} a month`} about={about} />)}
      </RadioGroup>
    </Dialog>
  )
}
