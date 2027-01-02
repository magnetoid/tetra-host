"use client"

import { useRouter } from "next/navigation"
import { useState } from "react"
import { toast } from "sonner"

import { Button } from "@/components/ui/button"
import { ConfirmDialog } from "@/components/ui/confirm-dialog"
import { api, reasonOf } from "@/lib/api-client"

export function Disconnect({ id, account, apps }: { id: string; account: string; apps: string[] }) {
  const router = useRouter()
  const [asking, setAsking] = useState(false)
  const [busy, setBusy] = useState(false)

  async function disconnect() {
    setAsking(false)
    setBusy(true)
    try {
      await api(`/github/connections/${encodeURIComponent(id)}`, { method: "DELETE" })
      toast(`${account} is disconnected.`)
      router.refresh()
    } catch (error) {
      toast.error(reasonOf(error))
    }
    setBusy(false)
  }

  return (
    <>
      <Button variant="link" aria-label={`Disconnect ${account}`} disabled={busy} onClick={() => setAsking(true)}>Disconnect</Button>
      <ConfirmDialog
        open={asking} danger title={`Disconnect ${account}?`} confirm="Disconnect"
        text={`${apps.length > 0 ? `${apps.join(", ")} can't be deployed until you connect it again, but ${apps.length === 1 ? "goes" : "go"} on running. ` : ""}To take away the panel's access altogether, also remove its app at GitHub.`}
        onConfirm={() => void disconnect()} onClose={() => setAsking(false)}
      />
    </>
  )
}
