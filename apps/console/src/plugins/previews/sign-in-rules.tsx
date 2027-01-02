"use client"

import { useRef, useState } from "react"

import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Field } from "@/components/ui/field"
import { Select } from "@/components/ui/select"
import { SwitchField } from "@/components/ui/switch"
import { Textarea } from "@/components/ui/textarea"

import { Line, Lines, Part, pretend, Preview, PreviewDialog } from "./preview"

const DEVICES = [
  { id: "1", who: "Sam Reed", what: "Chrome on a Mac", where: "Belgrade, Serbia", when: "now", here: true },
  { id: "2", who: "Sam Reed", what: "Safari on an iPhone", where: "Belgrade, Serbia", when: "2 hours ago", here: false },
  { id: "3", who: "Ada Lind", what: "Firefox on Linux", where: "Stockholm, Sweden", when: "yesterday", here: false },
  { id: "4", who: "Jon Park", what: "Chrome on Windows", where: "Unknown place", when: "9 days ago", here: false },
]

export function SignInRulesScreen() {
  const [twoStep, setTwoStep] = useState(true)
  const [limited, setLimited] = useState(false)
  const [devices, setDevices] = useState(DEVICES)
  const [asking, setAsking] = useState(false)
  const list = useRef<HTMLHeadingElement>(null)
  function signOut(device: (typeof DEVICES)[number]) {
    setDevices(devices.filter((d) => d !== device))
    list.current?.focus()
    pretend("that device is still signed in.")
  }
  return (
    <Preview title="Sign-in rules" text="What everybody in the team has to follow, and where they are signed in.">
      <Part title="Two-step sign-in">
        <div className="grid gap-[18px]">
          <SwitchField label="Everybody has to use it" about="1 of 4 people hasn't set it up yet: Jon Park." checked={twoStep} onCheckedChange={setTwoStep} />
          {twoStep && (
            <Field label="Time to set it up" help="After that, they can only open their own profile until it is done." className="max-w-[260px]">
              <Select defaultValue="7"><option value="0">At the next sign-in</option><option value="7">7 days</option><option value="30">30 days</option></Select>
            </Field>
          )}
        </div>
      </Part>
      <Part title="Sessions and places">
        <div className="grid gap-[18px]">
          <Field label="Sign out after" help="Counted from the last time somebody did something." className="max-w-[260px]">
            <Select defaultValue="30"><option value="1">1 day</option><option value="7">7 days</option><option value="30">30 days</option></Select>
          </Field>
          <SwitchField label="Only from these addresses" about="Also counts for API keys and the command line." checked={limited} onCheckedChange={setLimited} />
          {limited && (
            <Field label="Allowed addresses" help="One on each line. Keep your own in the list: 203.0.113.24.">
              <Textarea defaultValue={"203.0.113.0/24\n198.51.100.7"} rows={3} spellCheck={false} className="font-mono text-[13px]" />
            </Field>
          )}
          <div><Button variant="primary" onClick={() => pretend("no rule counts yet.")}>Save rules</Button></div>
        </div>
      </Part>
      <Part
        title="Signed-in devices" heading={list}
        action={<Button variant="danger" disabled={devices.length < 2} onClick={() => setAsking(true)}>Sign out everywhere</Button>}
      >
        <Lines label="Signed-in devices">
          {devices.map((device) => (
            <Line key={device.id} title={`${device.who}, ${device.what}`} about={`${device.where}. Last used ${device.when}.`}>
              {device.here ? <Badge tone="ok">This one</Badge> : (
                <Button aria-label={`Sign out ${device.who}, ${device.what}`} onClick={() => signOut(device)}>Sign out</Button>
              )}
            </Line>
          ))}
        </Lines>
      </Part>
      <PreviewDialog
        role="alertdialog" open={asking} title="Sign out everywhere?" text="Everybody in the team has to sign in again, except you on this device. API keys go on working."
        confirm="Sign out everywhere" danger onClose={() => setAsking(false)}
        onConfirm={() => { setDevices(devices.filter((d) => d.here)); setAsking(false); pretend("everybody is still signed in.") }}
      />
    </Preview>
  )
}
