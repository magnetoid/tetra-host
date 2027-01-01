"use client"

import { useRouter } from "next/navigation"
import { useRef, useState, type FormEvent } from "react"
import { toast } from "sonner"

import { Problem } from "@/components/ui/alert"
import { Button } from "@/components/ui/button"
import { Field } from "@/components/ui/field"
import { Input } from "@/components/ui/input"
import { SwitchField } from "@/components/ui/switch"
import type { BackupApp, BackupPlan } from "@/contract/backups"
import { api, reasonOf } from "@/lib/api-client"

type Typed = { time: string; here: string; away: string; paused: string[] }

const typedOf = (plan: BackupPlan): Typed => ({
  time: plan.time, here: String(plan.days_here), away: String(plan.days_away), paused: [...plan.paused_apps].sort(),
})
const isDays = (text: string, least: number, most: number) => /^\d+$/.test(text) && Number(text) >= least && Number(text) <= most

/** When backups are made, how long they stay in each place, and which apps stand still meanwhile. */
export function PlanForm({ environment, plan, apps, hasStorage }: {
  environment: string; plan: BackupPlan; apps: BackupApp[]; hasStorage: boolean
}) {
  const router = useRouter()
  const sending = useRef(false)
  const [saved, setSaved] = useState(() => typedOf(plan))
  const [typed, setTyped] = useState(saved)
  const [busy, setBusy] = useState(false)
  const [problem, setProblem] = useState<string | null>(null)
  const same = JSON.stringify(typed) === JSON.stringify(saved)
  const withFiles = apps.filter((app) => app.items.some((item) => item.kind === "files"))

  async function save(event: FormEvent) {
    event.preventDefault()
    if (same || sending.current) return
    if (!isDays(typed.here, 1, 7)) return setProblem("Keep backups on this server for 1 to 7 days.")
    if (!isDays(typed.away, 7, 90)) return setProblem("Keep backups off the server for 7 to 90 days.")
    sending.current = true
    setBusy(true)
    setProblem(null)
    try {
      const now = typedOf(await api<BackupPlan>(`/backups/plan?${new URLSearchParams({ environment_id: environment })}`, {
        method: "PUT",
        body: { time: typed.time, days_here: Number(typed.here), days_away: Number(typed.away), paused_apps: typed.paused },
      }))
      setSaved(now)
      setTyped(now)
      toast("Changes saved")
      router.refresh()
    } catch (error) {
      setProblem(reasonOf(error))
    } finally {
      sending.current = false
      setBusy(false)
    }
  }

  const field = (name: "time" | "here" | "away", label: string, help?: string) => (
    <Field label={label} className="content-start" help={help}>
      <Input
        type={name === "time" ? "time" : "number"}
        value={typed[name]}
        disabled={busy}
        onChange={(event) => setTyped({ ...typed, [name]: event.target.value })}
      />
    </Field>
  )

  return (
    <form noValidate onSubmit={save} className="grid max-w-[640px] gap-[18px]">
      <div className="grid gap-[18px] sm:grid-cols-3">
        {field("time", "Back up every day at", "In UTC.")}
        {field("here", "Keep on this server", "1 to 7 days.")}
        {field("away", "Keep off the server", hasStorage ? "7 to 90 days." : "7 to 90 days, once storage is connected.")}
      </div>
      {withFiles.map((app) => (
        <SwitchField
          key={app.app}
          label={`Pause ${app.name} while its files are copied`}
          about="Only for an app whose files change all the time. It doesn't answer meanwhile."
          checked={typed.paused.includes(app.app)}
          disabled={busy}
          onCheckedChange={(on) => setTyped({
            ...typed, paused: on ? [...typed.paused, app.app].sort() : typed.paused.filter((name) => name !== app.app),
          })}
        />
      ))}
      <Problem>{problem}</Problem>
      <div>
        <Button type="submit" variant="primary" disabled={same || busy}>Save changes</Button>
      </div>
    </form>
  )
}
