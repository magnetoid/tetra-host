"use client"

import { useRouter } from "next/navigation"
import { useState } from "react"
import { toast } from "sonner"

import { useRefreshWhile } from "@/components/project/use-refresh-while"
import { Button } from "@/components/ui/button"
import { Card } from "@/components/ui/card"
import type { Backup } from "@/contract/backups"
import { api, reasonOf } from "@/lib/api-client"

import { awayOf, hereOf, isBusy, whenOf } from "./words"

/** The panel's own backup: without it, nobody could open the others on a new server. */
export function PanelBackup({ backups }: { backups: Backup[] }) {
  const router = useRouter()
  const [busy, setBusy] = useState(false)
  const last = backups[0] ?? null
  useRefreshWhile(backups.some(isBusy))

  async function start() {
    setBusy(true)
    try {
      await api("/admin/backups/panel", { method: "POST" })
      toast("The backup of the panel has started.")
      router.refresh()
    } catch (error) {
      toast.error(reasonOf(error))
    } finally {
      setBusy(false)
    }
  }

  return (
    <Card aria-labelledby="panel-backup">
      <div className="flex flex-wrap items-start gap-3">
        <div className="mr-auto min-w-0 basis-[260px]">
          <h3 id="panel-backup" className="mb-1.5 font-semibold">The panel itself</h3>
          <p className={last?.status === "error" ? "text-status-err" : undefined}>{whenOf(last)}</p>
          {last && <p className="text-[13px] text-muted-foreground">{`On this server: ${hereOf(last)}. Off the server: ${awayOf(last)}.`}</p>}
          {[last?.error, last?.away_error].filter(Boolean).map((text) => (
            <p key={text} className="text-[13px] text-status-err wrap-anywhere">{text}</p>
          ))}
        </div>
        <Button disabled={busy || last?.status === "waiting" || last?.status === "running"} onClick={start}>Back up now</Button>
      </div>
    </Card>
  )
}
