"use client"

import { useState } from "react"

import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { CopyButton } from "@/components/ui/copy-button"
import { Field } from "@/components/ui/field"
import { Input } from "@/components/ui/input"
import { Select } from "@/components/ui/select"
import { SwitchField } from "@/components/ui/switch"

import { Line, Lines, Part, pretend, Preview } from "./preview"

const GROUPS = [
  { group: "Engineering", role: "Developer", people: 12 },
  { group: "Finance", role: "Billing", people: 3 },
  { group: "Everybody else", role: "Viewer", people: 41 },
]
const ROLES = ["Admin", "Developer", "Billing", "Viewer", "No access"]

export function CompanyScreen() {
  const [people, setPeople] = useState(true)
  const [log, setLog] = useState(false)
  return (
    <Preview title="Company sign-in" text="For companies that keep their people in one place, such as Microsoft Entra, Okta or Google Workspace.">
      <Part title="Sign-in with SAML" action={<Badge tone="warn">Not tested yet</Badge>}>
        <div className="grid max-w-[560px] gap-[18px]">
          <Field label="Metadata address" help="Your identity provider shows it. The panel reads the rest from there.">
            <Input type="url" defaultValue="https://login.northlight.example/saml/metadata" autoComplete="off" spellCheck={false} />
          </Field>
          <Field label="Email domain" help="Everybody with such an address is sent to your sign-in page."><Input defaultValue="northlight.example" autoComplete="off" /></Field>
          <div className="flex flex-wrap gap-2">
            <Button variant="primary" onClick={() => pretend("nobody's sign-in changed.")}>Save</Button>
            <Button onClick={() => pretend("no sign-in was tried.")}>Try signing in</Button>
          </div>
        </div>
      </Part>
      <Part title="People come and go by themselves">
        <div className="grid gap-5">
          <SwitchField label="Follow the company's list (SCIM)" about="Somebody who leaves the company loses access within minutes." checked={people} onCheckedChange={setPeople} />
          {people && (
            <>
              <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
                <p className="min-w-0 font-mono text-[13px] wrap-anywhere">https://panel.example/scim/northlight</p>
                <CopyButton text="https://panel.example/scim/northlight" what="SCIM address" />
              </div>
              <Lines label="Groups and roles">
                {GROUPS.map(({ group, role, people: count }) => (
                  <Line key={group} title={group} about={`${count} people`}>
                    <Select aria-label={`Role of ${group}`} defaultValue={role}>{ROLES.map((r) => <option key={r}>{r}</option>)}</Select>
                  </Line>
                ))}
              </Lines>
            </>
          )}
        </div>
      </Part>
      <Part title="Send the activity log on">
        <div className="grid gap-[18px]">
          <SwitchField label="Send every change to your own system" about="Within a minute, signed, and sent again when your system didn't answer." checked={log} onCheckedChange={setLog} />
          {log && (
            <div className="flex flex-wrap gap-4">
              <Field label="Kind"><Select defaultValue="https"><option value="https">Web address</option><option value="syslog">Syslog</option><option value="splunk">Splunk</option></Select></Field>
              <Field label="Address" className="flex-1 basis-60"><Input type="url" autoComplete="off" placeholder="https://logs.northlight.example/tetra" /></Field>
            </div>
          )}
          <Field label="Keep the log for" help="Nobody can change or delete an entry before that, not even an owner." className="max-w-[260px]">
            <Select defaultValue="1"><option value="1">1 year</option><option value="3">3 years</option><option value="7">7 years</option></Select>
          </Field>
        </div>
      </Part>
    </Preview>
  )
}
