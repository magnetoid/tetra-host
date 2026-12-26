"use client"

import { useRouter } from "next/navigation"
import { useId, useState } from "react"
import { toast } from "sonner"

import { Button } from "@/components/ui/button"
import { ConfirmDialog } from "@/components/ui/confirm-dialog"
import { Input } from "@/components/ui/input"
import { api, reasonOf } from "@/lib/api-client"

/** Removes the mail of a domain, after its name is typed. */
export function StopMail({ domain }: { domain: string }) {
  const id = useId()
  const router = useRouter()
  const [asking, setAsking] = useState(false)
  const [typed, setTyped] = useState("")
  const [busy, setBusy] = useState(false)

  async function stop() {
    setBusy(true)
    try {
      await api(`/mail/domains/${encodeURIComponent(domain)}`, { method: "DELETE" })
      toast(`Mail for ${domain} is stopped.`)
      setAsking(false)
      router.refresh()
    } catch (error) {
      toast.error(reasonOf(error))
    }
    setBusy(false)
  }

  return (
    <section aria-labelledby="stop-mail" className="rounded-lg border border-status-err/40 p-4">
      <h2 id="stop-mail" className="text-base font-semibold">Stop mail for this domain</h2>
      <p className="mt-1 mb-3 text-muted-foreground">Mail sent to {domain} is then refused, and its aliases are deleted. Delete its mailboxes first. The domain itself stays.</p>
      <Button variant="danger" onClick={() => setAsking(true)}>Stop mail for this domain</Button>
      <ConfirmDialog
        open={asking} danger title={`Stop mail for ${domain}?`}
        text="Mail sent to it is refused, and its aliases are deleted. This can't be undone."
        confirm="Stop mail" disabled={busy || typed.trim().toLowerCase() !== domain} onConfirm={stop}
        onClose={() => setAsking(false)}
      >
        <div className="mt-4 grid gap-1.5">
          <label htmlFor={id} className="font-medium">Type the domain to stop its mail</label>
          <Input id={id} autoComplete="off" value={typed} onChange={(e) => setTyped(e.target.value)} />
        </div>
      </ConfirmDialog>
    </section>
  )
}
