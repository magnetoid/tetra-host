"use client"

import { useRouter } from "next/navigation"
import { useState } from "react"

import { useRefreshWhile } from "@/components/project/use-refresh-while"
import { Alert, Problem } from "@/components/ui/alert"
import { Badge } from "@/components/ui/badge"
import { Card } from "@/components/ui/card"
import { ConfirmDialog } from "@/components/ui/confirm-dialog"
import { SwitchField } from "@/components/ui/switch"
import type { AttackWatch } from "@/contract/attacks"
import { api, reasonOf } from "@/lib/api-client"
import { formatDayTime } from "@/lib/format"

import { WATCH } from "./words"

export function WatchSwitch({ watch }: { watch: AttackWatch }) {
  const router = useRouter()
  const [asking, setAsking] = useState(false)
  const [busy, setBusy] = useState(false)
  const [problem, setProblem] = useState<string | null>(null)
  useRefreshWhile(watch.state === "starting")

  async function change(wanted: boolean) {
    setAsking(false)
    setBusy(true)
    setProblem(null)
    try {
      await api<AttackWatch>("/admin/security", { method: "PUT", body: { wanted } })
      router.refresh()
    } catch (error) {
      setProblem(reasonOf(error))
    }
    setBusy(false)
  }

  return (
    <div className="grid gap-4">
      <Card className="flex flex-wrap items-start justify-between gap-4">
        <SwitchField
          label="Watch for attacks" checked={watch.wanted} disabled={busy || (!watch.router && !watch.wanted)}
          about={`CrowdSec ${watch.version}${watch.seen_at ? `. Last answered ${formatDayTime(watch.seen_at)}` : ""}`}
          onCheckedChange={(wanted) => (wanted ? void change(true) : setAsking(true))}
        />
        <Badge tone={WATCH[watch.state].tone}>{WATCH[watch.state].name}</Badge>
      </Card>
      <Problem>{problem}</Problem>
      {!watch.router && <Alert tone="warn" title="There is no router on this server">So there is no log to watch.</Alert>}
      {watch.state === "starting" && (
        <Alert tone="info" live="status" title="CrowdSec is starting">The first time it is downloaded, which can take a few minutes.</Alert>
      )}
      {watch.state === "starting" && watch.problem && (
        <Alert tone="error" title="It couldn't be started">{watch.problem} The panel tries again every minute.</Alert>
      )}
      {watch.state === "stopped" && (
        <Alert tone="error" title="Nobody watches for attacks now">{watch.problem || "CrowdSec doesn't answer. The panel tries again every minute."}</Alert>
      )}
      <ConfirmDialog
        open={asking} title="Stop watching for attacks?" confirm="Stop watching" onClose={() => setAsking(false)} onConfirm={() => change(false)}
        text="New attacks won't be seen. Those that were found stay on Security."
      />
    </div>
  )
}
