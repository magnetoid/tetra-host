"use client"

import { useRef, useState } from "react"

import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Radio, RadioGroup } from "@/components/ui/choice"
import { SwitchField } from "@/components/ui/switch"

import { Line, Lines, Part, pretend, Preview } from "./preview"

const WAITING = [
  { id: "1", what: "New checkout page", about: "web, asked by Ada Lind 20 minutes ago. 6 files changed." },
  { id: "2", what: "Newer version of the image library", about: "api, asked by Claude for Ada Lind an hour ago. 1 file changed." },
]
const DONE = [
  { id: "3", what: "Spring menu", about: "Approved by Sam Reed yesterday", ok: true },
  { id: "4", what: "Remove old addresses", about: "Declined by Sam Reed 3 days ago: “Two partners still link to them.”", ok: false },
]

export function ApprovalsScreen() {
  const [needed, setNeeded] = useState(true)
  const [who, setWho] = useState("other")
  const [waiting, setWaiting] = useState(WAITING)
  const [done, setDone] = useState(DONE)
  /** What has one yes of the two it needs. */
  const [half, setHalf] = useState<string[]>([])
  const list = useRef<HTMLHeadingElement>(null)
  function answer(ask: (typeof WAITING)[number], ok: boolean) {
    list.current?.focus()
    if (ok && needed && who === "two") {
      setHalf([...half, ask.id])
      return pretend("nobody was asked for the second yes.")
    }
    setWaiting(waiting.filter((w) => w !== ask))
    setDone([{ id: ask.id, what: ask.what, about: `${ok ? "Approved" : "Declined"} by you just now`, ok }, ...done])
    pretend(ok ? "nothing was deployed." : "nobody was told.")
  }
  return (
    <Preview title="Approvals" text="Somebody else looks before a new version goes live.">
      <Part title={`Waiting for a yes (${waiting.length})`} heading={list}>
        {waiting.length === 0 ? <p className="text-muted-foreground">Nothing is waiting.</p> : (
          <Lines label="Waiting for a yes">
            {waiting.map((ask) => (
              <Line key={ask.id} title={ask.what} about={ask.about}>
                <div className="flex items-center gap-2">
                  {half.includes(ask.id) && <Badge>1 of 2 said yes</Badge>}
                  <Button aria-label={`Decline ${ask.what}`} onClick={() => answer(ask, false)}>Decline</Button>
                  {!half.includes(ask.id) && <Button variant="primary" aria-label={`Approve ${ask.what}`} onClick={() => answer(ask, true)}>Approve</Button>}
                </div>
              </Line>
            ))}
          </Lines>
        )}
      </Part>
      <Part title="The rule">
        <div className="grid gap-5">
          <SwitchField label="Ask before a version goes live" about="Previews of branches never wait. Going back to an earlier version doesn't either." checked={needed} onCheckedChange={setNeeded} />
          {needed && (
            <RadioGroup legend="Who can say yes" value={who} onChange={setWho}>
              <Radio value="admins" label="Any owner or admin" about="Also the one who asked." />
              <Radio value="other" label="An owner or admin who didn't ask" about="Nobody approves their own work." />
              <Radio value="two" label="Two of them" />
            </RadioGroup>
          )}
          <div><Button variant="primary" onClick={() => pretend("versions still go live at once.")}>Save rule</Button></div>
        </div>
      </Part>
      <Part title="Answered">
        <Lines label="Answered">
          {done.map((past) => <Line key={past.id} title={past.what} about={past.about}><Badge tone={past.ok ? "ok" : "off"}>{past.ok ? "Approved" : "Declined"}</Badge></Line>)}
        </Lines>
      </Part>
    </Preview>
  )
}
