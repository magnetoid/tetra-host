"use client"

import { useRouter } from "next/navigation"
import { useState, type FormEvent } from "react"
import { toast } from "sonner"

import { Problem } from "@/components/ui/alert"
import { Button } from "@/components/ui/button"
import { Field } from "@/components/ui/field"
import { Input } from "@/components/ui/input"
import { ShownOnce } from "@/components/ui/shown-once"
import { api, reasonOf } from "@/lib/api-client"

/** Makes the key that opens every backup, and asks for it again so that it was really written down. */
export function SetupKey({ made: madeBefore }: { made: boolean }) {
  const router = useRouter()
  const [made, setMade] = useState(madeBefore)
  const [key, setKey] = useState<string | null>(null)
  const [typed, setTyped] = useState("")
  const [busy, setBusy] = useState(false)
  const [problem, setProblem] = useState<string | null>(null)

  async function send(work: () => Promise<void>) {
    if (busy) return
    setBusy(true)
    setProblem(null)
    try {
      await work()
    } catch (error) {
      setProblem(reasonOf(error))
    } finally {
      setBusy(false)
    }
  }

  const make = () => send(async () => {
    setKey((await api<{ key: string }>("/admin/backups/recovery-key", { method: "POST" })).key)
    setMade(true)
    setTyped("")
  })
  const confirm = (event: FormEvent) => {
    event.preventDefault()
    return send(async () => {
      await api("/admin/backups/recovery-key/confirm", { method: "POST", body: { key: typed.trim() } })
      toast("Recovery key confirmed. Backups start tonight.")
      router.refresh()
    })
  }

  return (
    <>
      <p className="mb-4 max-w-[640px] text-muted-foreground">
        It opens the panel's own backup, which holds the keys to all the others. It is shown once. Keep it outside this server.
      </p>
      {made && (
        <form noValidate onSubmit={confirm} className="mb-4 flex max-w-[640px] flex-wrap items-end gap-2">
          <Field label="Type the key you wrote down" className="flex-1 basis-[260px]">
            <Input value={typed} autoComplete="off" spellCheck={false} onChange={(event) => setTyped(event.target.value)} />
          </Field>
          <Button type="submit" variant="primary" disabled={busy || !typed.trim()}>Confirm</Button>
        </form>
      )}
      <Problem className="mb-3">{problem}</Problem>
      <Button variant={made ? undefined : "primary"} disabled={busy} onClick={make}>
        {made ? "Make another key" : "Make the recovery key"}
      </Button>
      {key && (
        <ShownOnce
          title="Your recovery key"
          text="Write it down or save it in a password manager, outside this server. It isn't shown again."
          value={key}
          what="Key"
          onDone={() => setKey(null)}
        >
          <p className="mt-3 text-status-err">If the server and the recovery key are both lost, the backups can't be opened by anybody.</p>
        </ShownOnce>
      )}
    </>
  )
}
