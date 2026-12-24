"use client"

import { useRouter } from "next/navigation"
import { useRef, useState } from "react"
import { toast } from "sonner"

import { ConfirmDialog } from "@/components/ui/confirm-dialog"
import { Input } from "@/components/ui/input"
import type { Backup } from "@/contract/backups"
import { api, reasonOf } from "@/lib/api-client"
import { formatDayTime } from "@/lib/format"

/** Asks for the app's name, since what it has now is replaced. */
export function RestoreDialog({ backup, onClose }: { backup: Backup; onClose: () => void }) {
  const router = useRouter()
  const sending = useRef(false)
  const [typed, setTyped] = useState("")
  const { app } = backup

  async function restore() {
    if (sending.current) return
    sending.current = true
    try {
      await api(`/backups/${encodeURIComponent(backup.id)}/restore`, { method: "POST", body: { confirm: typed.trim() } })
      toast(`Restoring ${app}. It is offline until that is done.`)
      router.refresh()
    } catch (error) {
      toast.error(reasonOf(error))
    } finally {
      onClose()
    }
  }

  return (
    <ConfirmDialog
      open
      title={`Restore ${backup.label} from ${formatDayTime(backup.created_at)}?`}
      text={`${app} is offline meanwhile. What it has now is backed up first, so you can go back.`}
      confirm="Restore"
      danger
      disabled={typed.trim() !== app}
      onConfirm={restore}
      onClose={onClose}
    >
      {backup.note && <p className="mt-3 text-status-warn">{backup.note}</p>}
      <label className="mt-4 grid gap-1.5 wrap-anywhere">
        {`Type ${app} to confirm`}
        <Input value={typed} autoComplete="off" onChange={(event) => setTyped(event.target.value)} />
      </label>
    </ConfirmDialog>
  )
}
