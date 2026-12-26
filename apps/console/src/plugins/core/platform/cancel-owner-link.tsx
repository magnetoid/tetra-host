"use client"

import { useRouter } from "next/navigation"
import { useState } from "react"
import { toast } from "sonner"

import { Button } from "@/components/ui/button"
import type { AccountInvite } from "@/contract/accounts"
import { api, reasonOf } from "@/lib/api-client"

/** Ends a link that wasn't used, such as one that went to a wrong address. */
export function CancelOwnerLink({ slug, invite }: { slug: string; invite: AccountInvite }) {
  const router = useRouter()
  const [busy, setBusy] = useState(false)

  async function cancel() {
    setBusy(true)
    try {
      await api(`/admin/accounts/${encodeURIComponent(slug)}/invites/${encodeURIComponent(invite.id)}`, { method: "DELETE" })
      toast(`The link for ${invite.email} no longer works.`)
      router.refresh()
    } catch (error) {
      toast.error(reasonOf(error))
    } finally {
      setBusy(false)
    }
  }

  return (
    <Button variant="link" aria-label={`Cancel the link for ${invite.email}`} disabled={busy} onClick={cancel}>Cancel the link</Button>
  )
}
