"use client"

import { useState } from "react"

import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Checkbox } from "@/components/ui/choice"
import { Field } from "@/components/ui/field"
import { Select } from "@/components/ui/select"

import { Line, Lines, Part, pretend, Preview } from "./preview"

const CHANNELS = ["Email", "Slack", "Discord"] as const
type Channel = (typeof CHANNELS)[number]
const ALERTS: { name: string; about: string; to: Channel[] }[] = [
  { name: "A site is down", about: "It didn't answer for 2 minutes. You also hear when it is back.", to: ["Email", "Slack"] },
  { name: "A deployment failed", about: "The version before it stays live.", to: ["Slack"] },
  { name: "A backup failed", about: "Also when there is no copy off the server after a day.", to: ["Email"] },
  { name: "A disk is almost full", about: "From 85 percent, and again at 95.", to: ["Email"] },
  { name: "A certificate is about to end", about: "14 days before, if it wasn't renewed.", to: ["Email"] },
  { name: "An app keeps restarting", about: "5 times within 10 minutes.", to: [] },
  { name: "Somebody signed in from a new device", about: "Goes to that person and to the owners.", to: ["Email"] },
]

export function AlertsScreen() {
  const [alerts, setAlerts] = useState(ALERTS)
  const [on, setOn] = useState<Channel[]>(["Email", "Slack"])
  return (
    <Preview title="Alerts" text="The panel tells you when something needs you, without a check that you have to make first.">
      <Part title="Where alerts go">
        <Lines label="Where alerts go">
          {CHANNELS.map((channel) => {
            const connected = on.includes(channel)
            return (
              <Line
                key={channel} title={channel}
                about={channel === "Email" ? "The owners and admins of the team." : connected ? "The channel #hosting." : "Sends to a channel that you choose."}
              >
                <Badge tone={connected ? "ok" : "off"}>{connected ? "On" : "Not connected"}</Badge>
                {connected ? (
                  <Button aria-label={`Send a test to ${channel}`} onClick={() => pretend("no test was sent.")}>Send a test</Button>
                ) : (
                  <Button aria-label={`Connect ${channel}`} onClick={() => { setOn([...on, channel]); pretend(`${channel} isn't connected.`) }}>Connect</Button>
                )}
              </Line>
            )
          })}
        </Lines>
      </Part>
      <Part title="What you hear about">
        <Lines label="What you hear about">
          {alerts.map((alert) => (
            <Line key={alert.name} title={alert.name} about={alert.about}>
              <div role="group" aria-label={alert.name} className="flex flex-wrap gap-x-4 gap-y-2">
                {CHANNELS.map((channel) => (
                  <Checkbox
                    key={channel} label={channel} disabled={!on.includes(channel)} checked={alert.to.includes(channel)}
                    onChange={({ target }) => setAlerts(alerts.map((a) => a !== alert ? a : {
                      ...a, to: target.checked ? [...a.to, channel] : a.to.filter((c) => c !== channel),
                    }))}
                  />
                ))}
              </div>
            </Line>
          ))}
        </Lines>
        <div className="mt-5 flex flex-wrap items-end gap-4">
          <Field label="Quiet hours" help="A site that is down always gets through.">
            <Select defaultValue="night"><option value="none">None</option><option value="night">22:00 to 07:00</option><option value="weekend">Nights and weekends</option></Select>
          </Field>
        </div>
        <Button variant="primary" className="mt-5" onClick={() => pretend("no alert will be sent.")}>Save alerts</Button>
      </Part>
    </Preview>
  )
}
