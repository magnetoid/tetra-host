"use client"

import { useRouter } from "next/navigation"
import { useState, type FormEvent } from "react"
import { toast } from "sonner"

import { Button } from "@/components/ui/button"
import { ConfirmDialog } from "@/components/ui/confirm-dialog"
import { Input } from "@/components/ui/input"
import type { BackupStorage } from "@/contract/backups"
import { api, reasonOf } from "@/lib/api-client"

const EMPTY = { bucket: "", key_id: "", secret: "" }

/** Connects a bucket at Backblaze B2, or gives it a new key. The key is sent once and never shown again. */
export function StorageForm({ connected, bucket }: { connected: boolean; bucket: string }) {
  const router = useRouter()
  const [open, setOpen] = useState(!connected)
  const [typed, setTyped] = useState({ ...EMPTY, bucket })
  const [busy, setBusy] = useState(false)
  const [problem, setProblem] = useState<string | null>(null)
  const [leaving, setLeaving] = useState(false)

  function submit(event: FormEvent) {
    event.preventDefault()
    if (connected && typed.bucket.trim() !== bucket) setLeaving(true)
    else void connect(false)
  }

  async function connect(leaveOld: boolean) {
    if (busy) return
    setLeaving(false)
    setBusy(true)
    setProblem(null)
    try {
      const body = { bucket: typed.bucket.trim(), key_id: typed.key_id.trim(), secret: typed.secret.trim(), leave_old: leaveOld }
      const storage = await api<BackupStorage>("/admin/backups/storage", { method: "PUT", body })
      setTyped({ ...EMPTY, bucket: storage.bucket })
      setOpen(false)
      toast(storage.protected ? "Storage connected and protected." : "Storage connected, but it isn't protected yet.")
      router.refresh()
    } catch (error) {
      setProblem(reasonOf(error))
    } finally {
      setBusy(false)
    }
  }

  if (!open) return <Button onClick={() => setOpen(true)}>Change the key</Button>

  const field = (name: keyof typeof EMPTY, label: string, type = "text") => (
    <label className="grid gap-1.5">
      <span className="font-medium">{label}</span>
      <Input
        type={type} value={typed[name]} autoComplete="off" spellCheck={false} disabled={busy}
        onChange={(event) => setTyped({ ...typed, [name]: event.target.value })}
      />
    </label>
  )
  return (
    <form noValidate onSubmit={submit} className="grid max-w-[560px] gap-[18px]">
      {field("bucket", "Bucket")}
      {field("key_id", "Key ID")}
      {field("secret", "Application key", "password")}
      {problem && <p role="alert" className="text-status-err wrap-anywhere">{problem}</p>}
      <div className="flex gap-2">
        <Button type="submit" variant="primary" disabled={busy || Object.values(typed).some((text) => !text.trim())}>
          {busy ? "Checking" : "Connect"}
        </Button>
        {connected && <Button disabled={busy} onClick={() => setOpen(false)}>Cancel</Button>}
      </div>
      <ConfirmDialog
        open={leaving}
        title="Change the bucket?"
        text={`What is still on this server is copied to ${typed.bucket.trim()}. Backups that are only in ${bucket} can't be restored from the panel any more.`}
        confirm="Change the bucket"
        danger
        onConfirm={() => connect(true)}
        onClose={() => setLeaving(false)}
      />
    </form>
  )
}
