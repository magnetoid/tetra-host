"use client"

import { useRouter } from "next/navigation"
import { useRef, useState } from "react"
import { toast } from "sonner"

import { useRefreshWhile } from "@/components/project/use-refresh-while"
import { Button } from "@/components/ui/button"
import type { Backup } from "@/contract/backups"
import { api, reasonOf } from "@/lib/api-client"
import { formatDayTime, formatSize } from "@/lib/format"

import { RestoreDialog } from "./restore-dialog"
import { isBusy, whenOf } from "./words"

const FIRST = 10

const WHY: Record<string, string> = { manual: "made by hand", before_restore: "made before a restore" }

function where(b: Backup): string {
  if (b.here && b.away) return "on this server and off it"
  if (b.here) return "on this server"
  return b.away ? "off the server" : "in neither place any more"
}

/** Every backup of the environment, the newest first. */
export function BackupHistory({ environment, backups, canChange }: { environment: string; backups: Backup[]; canChange: boolean }) {
  const router = useRouter()
  const sending = useRef(false)
  const [all, setAll] = useState(false)
  const [restoring, setRestoring] = useState<Backup | null>(null)
  const waiting = backups.some((b) => b.status === "waiting" || b.status === "running")
  useRefreshWhile(backups.some(isBusy))

  async function backUp() {
    if (sending.current) return
    sending.current = true
    try {
      await api(`/backups?${new URLSearchParams({ environment_id: environment })}`, { method: "POST", body: {} })
      toast("The backup has started.")
      router.refresh()
    } catch (error) {
      toast.error(reasonOf(error))
    } finally {
      sending.current = false
    }
  }

  return (
    <section aria-labelledby="all-backups" className="mt-8">
      <div className="mb-3 flex items-center gap-3">
        <h3 id="all-backups" className="mr-auto text-base font-semibold">All backups</h3>
        {canChange && <Button disabled={waiting} onClick={backUp}>Back up now</Button>}
      </div>
      {backups.length === 0 ? (
        <p className="text-muted-foreground">No backups yet. The first one is made at the time above.</p>
      ) : (
        <ul className="border-t border-border">
          {(all ? backups : backups.slice(0, FIRST)).map((b) => (
            <li key={b.id} className="flex flex-wrap items-center gap-x-3 gap-y-1 border-b border-border py-3">
              <div className="min-w-0 grow basis-[260px] wrap-anywhere">
                <p>
                  <span className="font-medium">{whenOf(b)}</span>
                  <span className="text-muted-foreground">{` ${b.label}`}</span>
                </p>
                {b.status === "ok" && (
                  <p className="text-[13px] text-muted-foreground">
                    {[formatSize(b.size_bytes), where(b), WHY[b.trigger]].filter(Boolean).join(", ")}
                  </p>
                )}
                {[b.error, b.away_error && `The copy off the server failed: ${b.away_error}`, b.restore_error].filter(Boolean).map((text) => (
                  <p key={text} className="text-[13px] text-status-err">{text}</p>
                ))}
                {b.restore_status === "ok" && b.restored_at && (
                  <p className="text-[13px] text-status-ok">{`Restored on ${formatDayTime(b.restored_at)}`}</p>
                )}
              </div>
              {canChange && b.status === "ok" && (b.here || b.away) && (
                <Button
                  disabled={backups.some((other) => other.app === b.app && other.restore_status === "running")}
                  aria-label={`Restore ${b.label} of ${formatDayTime(b.created_at)}`}
                  onClick={() => setRestoring(b)}
                >
                  Restore
                </Button>
              )}
            </li>
          ))}
        </ul>
      )}
      {!all && backups.length > FIRST && (
        <Button className="mt-3" onClick={() => setAll(true)}>{`Show all ${backups.length}`}</Button>
      )}
      {restoring && <RestoreDialog backup={restoring} onClose={() => setRestoring(null)} />}
    </section>
  )
}
