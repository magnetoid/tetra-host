"use client"

import { useState } from "react"

import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Radio, RadioGroup } from "@/components/ui/choice"
import { Field } from "@/components/ui/field"
import { Input } from "@/components/ui/input"

import { Line, Lines, Part, pretend, Preview } from "./preview"

const EXAMPLE = "panel.brightside.example"
/** White text can be read on each of them. */
const COLOURS = { Blue: "#3d63f0", Green: "#15803d", Violet: "#7c3aed", Red: "#b91c1c", Black: "#18181b" }
type Colour = keyof typeof COLOURS

export function BrandingScreen() {
  const [name, setName] = useState("Brightside Hosting")
  const [colour, setColour] = useState<Colour>("Green")
  const [address, setAddress] = useState(EXAMPLE)
  const checked = address === EXAMPLE ? <Badge tone="ok">In place</Badge> : <Badge>Not checked</Badge>
  const shown = name.trim() || "Your name"
  return (
    <Preview title="Branding" text="The name, colour and address that a reseller's customers see instead of ours.">
      <div className="grid grid-cols-[minmax(0,1fr)] gap-5 lg:grid-cols-2">
        <Part title="Name and colour">
          <div className="grid gap-[18px]">
            <Field label="Name"><Input value={name} autoComplete="off" onChange={(event) => setName(event.target.value)} /></Field>
            <RadioGroup legend="Colour" value={colour} onChange={setColour}>
              {(Object.keys(COLOURS) as Colour[]).map((c) => <Radio key={c} value={c} label={c} />)}
            </RadioGroup>
            <Field label="Help page" optional help="Where “Help” in the menu leads."><Input type="url" autoComplete="off" placeholder="https://help.brightside.example" /></Field>
            <div><Button variant="primary" onClick={() => pretend("the panel looks as it did.")}>Save look</Button></div>
          </div>
        </Part>
        <Part title="How it looks">
          <div role="img" aria-label={`The sign-in page of ${shown}, in ${colour.toLowerCase()}`} className="grid gap-3 rounded-lg border border-border bg-muted p-6">
            <div className="flex min-w-0 items-center gap-2.5">
              <span className="grid size-8 shrink-0 place-items-center rounded-md font-semibold text-white" style={{ background: COLOURS[colour] }}>{[...shown][0].toUpperCase()}</span>
              <span className="min-w-0 truncate font-semibold">{shown}</span>
            </div>
            <div className="h-9 rounded-md border border-border bg-background" />
            <div className="h-9 rounded-md border border-border bg-background" />
            <div className="grid h-9 place-items-center rounded-md font-medium text-white" style={{ background: COLOURS[colour] }}>Sign in</div>
          </div>
        </Part>
      </div>
      <Part title="Address and email">
        <Field label="Address of the panel" className="mb-5 max-w-[420px]"><Input value={address} autoComplete="off" spellCheck={false} onChange={(event) => setAddress(event.target.value)} /></Field>
        <Lines label="What is set up">
          <Line title="The address leads here" about={`A CNAME record of ${address.trim() || "your address"} to panel.example`}>{checked}</Line>
          <Line title="Certificate" about="Made once the address leads here">{checked}</Line>
          <Line title="Email from their own domain" about="Invitations and alerts come from hello@brightside.example"><Badge tone="warn">SPF is missing</Badge></Line>
        </Lines>
        <Button variant="primary" className="mt-5" onClick={() => pretend("no address was checked or kept.")}>Save and check</Button>
      </Part>
    </Preview>
  )
}
