"use client"

import { useRouter } from "next/navigation"
import { useRef } from "react"
import { toast } from "sonner"

import { useRefreshWhile } from "@/components/project/use-refresh-while"
import { Button } from "@/components/ui/button"
import type { Backup } from "@/contract/backups"
import { api, reasonOf } from "@/lib/api-client"

import { isBusy } from "./words"

/** Copies every app of the environment. `backups` are those on the page, which follows them until they are done. */
export function BackUpNow({ environment, backups, canChange }: { environment: string; backups: Backup[]; canChange: boolean }) {
  const router = useRouter()
  const sending = useRef(false)
  useRefreshWhile(backups.some(isBusy))
  if (!canChange) return null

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
    <div className="mt-4 flex flex-wrap items-center gap-x-3 gap-y-1.5">
      <Button disabled={backups.some((b) => b.status === "waiting" || b.status === "running")} onClick={backUp}>Back up now</Button>
      <p className="text-[13px] text-muted-foreground">It copies every app of this environment.</p>
    </div>
  )
}
