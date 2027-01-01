"use client"

import { useRouter } from "next/navigation"
import { useState } from "react"
import { toast } from "sonner"

import { Button } from "@/components/ui/button"
import { api, reasonOf } from "@/lib/api-client"

/** What stands over the list. The keyboard goes there when the row it was in is gone. */
export const LIST_ID = "popular-list"

/** Takes a project out of the popular lists for everybody, or puts it back. For platform admins. */
export function HideRepo({ repo, name, hidden = false }: { repo: string; name: string; hidden?: boolean }) {
  const router = useRouter()
  const [busy, setBusy] = useState(false)

  async function change() {
    setBusy(true)
    try {
      const { message } = await api<{ message: string }>("/marketplace/popular/hidden", { method: "PUT", body: { repo, hidden: !hidden } })
      toast.success(message)
      document.getElementById(LIST_ID)?.focus()
      router.refresh()
    } catch (error) {
      toast.error(reasonOf(error))
    } finally {
      setBusy(false)
    }
  }

  return (
    <Button disabled={busy} onClick={change} aria-label={hidden ? `Show again: ${name}` : `Hide ${name}`}>
      {hidden ? "Show again" : "Hide"}
    </Button>
  )
}
