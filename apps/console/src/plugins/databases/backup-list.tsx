"use client"

import Link from "next/link"
import { useRouter } from "next/navigation"
import { useRef, useState } from "react"
import { toast } from "sonner"

import { Button } from "@/components/ui/button"
import { ConfirmDialog } from "@/components/ui/confirm-dialog"
import { Field } from "@/components/ui/field"
import { Input } from "@/components/ui/input"
import type { DatabaseBackup } from "@/contract/databases"
import { api, reasonOf } from "@/lib/api-client"
import { formatDayTime, formatSize } from "@/lib/format"

function stateOf(backup: DatabaseBackup): string {
  if (backup.restore_status === "running") return "Restoring now"
  if (backup.status === "running") return "Backing up now"
  if (backup.status === "error") return "Failed"
  return formatSize(backup.size_bytes)
}

/** Newest first. Restoring asks for the name, since it replaces what is there now. */
export function BackupList({
  id, name, engine, supported, backups, settings,
}: {
  id: string
  name: string
  engine: string
  supported: boolean
  backups: DatabaseBackup[]
  /** Where the time of its backups is set. */
  settings: string
}) {
  const router = useRouter()
  const sending = useRef(false)
  const [restoring, setRestoring] = useState<DatabaseBackup | null>(null)
  const [deleting, setDeleting] = useState<DatabaseBackup | null>(null)
  const [typed, setTyped] = useState("")
  const busy = backups.some((b) => b.status === "running" || b.restore_status === "running")
  const base = `/databases/${encodeURIComponent(id)}/backups`

  async function send(path: string, method: "POST" | "DELETE", done: string) {
    if (sending.current) return
    sending.current = true
    try {
      await api(path, { method })
      toast(done)
      router.refresh()
    } catch (error) {
      toast.error(reasonOf(error))
    } finally {
      sending.current = false
      setRestoring(null)
      setDeleting(null)
    }
  }

  return (
    <section aria-labelledby="backups">
      <div className="mb-3 flex items-center gap-3">
        <h3 id="backups" className="mr-auto text-base font-semibold">Backups</h3>
        {supported && (
          <Button disabled={busy} onClick={() => send(base, "POST", `Backing up ${name}.`)}>Back up now</Button>
        )}
      </div>
      {!supported ? (
        <p className="text-muted-foreground">{engine} can't be backed up yet.</p>
      ) : backups.length === 0 ? (
        <p className="text-muted-foreground">
          No backups yet. The first one is made at the time set in the <Link href={settings} className="text-link underline">project's settings</Link>, or now with Back up now.
        </p>
      ) : (
        <ul className="border-t border-border">
          {backups.map((backup) => (
            <li key={backup.id} className="flex flex-wrap items-center gap-x-3 gap-y-1 border-b border-border py-3">
              <div className="mr-auto min-w-0">
                <div className="font-medium">{formatDayTime(backup.created_at)}</div>
                {backup.trigger === "before_restore" && (
                  <div className="text-[13px] text-muted-foreground">Made before a restore</div>
                )}
                {backup.status === "error" && backup.error && (
                  <div className="text-[13px] text-status-err wrap-anywhere">{backup.error}</div>
                )}
                {backup.restore_status === "error" && (
                  <div className="text-[13px] text-status-err wrap-anywhere">{backup.restore_error || "The restore failed."}</div>
                )}
                {backup.restore_status === "ok" && backup.restored_at && (
                  <div className="text-[13px] text-status-ok">{`Restored on ${formatDayTime(backup.restored_at)}`}</div>
                )}
              </div>
              <span className="text-[13px] text-muted-foreground">{stateOf(backup)}</span>
              {backup.status === "ok" && (
                <Button disabled={busy} onClick={() => { setTyped(""); setRestoring(backup) }}>Restore</Button>
              )}
              {backup.status !== "running" && (
                <Button disabled={busy} onClick={() => setDeleting(backup)}>Delete</Button>
              )}
            </li>
          ))}
        </ul>
      )}
      <ConfirmDialog
        open={restoring !== null}
        title={`Restore ${name} from ${restoring ? formatDayTime(restoring.created_at) : ""}?`}
        text={`What is in ${name} now is replaced by this backup. It is backed up first, so you can go back.`}
        confirm="Restore"
        danger
        disabled={typed !== name}
        onConfirm={() => restoring && send(`${base}/${restoring.id}/restore`, "POST", `Restoring ${name}. It takes a few minutes.`)}
        onClose={() => setRestoring(null)}
      >
        <Field label={<>Type {name} to confirm</>} className="mt-4 wrap-anywhere">
          <Input value={typed} autoComplete="off" onChange={(event) => setTyped(event.target.value)} />
        </Field>
      </ConfirmDialog>
      <ConfirmDialog
        open={deleting !== null}
        title="Delete this backup?"
        text={deleting ? `The backup of ${formatDayTime(deleting.created_at)} is deleted. This can't be undone.` : undefined}
        confirm="Delete backup"
        danger
        onConfirm={() => deleting && send(`${base}/${deleting.id}`, "DELETE", "Backup deleted.")}
        onClose={() => setDeleting(null)}
      />
    </section>
  )
}
