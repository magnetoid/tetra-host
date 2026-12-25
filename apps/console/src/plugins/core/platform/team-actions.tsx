"use client"

import { useRouter } from "next/navigation"
import { useState } from "react"
import { toast } from "sonner"

import { Button } from "@/components/ui/button"
import { ConfirmDialog } from "@/components/ui/confirm-dialog"
import type { AccountRow } from "@/contract/accounts"
import type { TeamChange, TeamState } from "@/contract/platform"
import { api, reasonOf } from "@/lib/api-client"
import { ApiError } from "@/lib/errors"

type Step = {
  label: string
  done: string
  /** What it means, for the steps that ask first. */
  warning?: string
}

const STEPS: Record<TeamChange, Step> = {
  approve: { label: "Approve", done: "approved" },
  reject: { label: "Reject", done: "rejected", warning: "You can't undo this here." },
  suspend: {
    label: "Suspend", done: "suspended",
    warning: "Its people can look but not change anything until you reactivate it. Its sites stay online.",
  },
  reactivate: { label: "Reactivate", done: "reactivated" },
}

/** The steps the backend allows from each state. */
const NEXT: Record<TeamState, TeamChange[]> = {
  pending: ["approve", "reject"], active: ["suspend"], suspended: ["reactivate"], rejected: [],
}

export function TeamActions({ account }: { account: Pick<AccountRow, "slug" | "name" | "status"> }) {
  const router = useRouter()
  const [busy, setBusy] = useState(false)
  const [asking, setAsking] = useState<TeamChange | null>(null)

  async function send(change: TeamChange) {
    setAsking(null)
    setBusy(true)
    try {
      await api(`/tenants/${account.slug}/${change}`, { method: "POST" })
      toast(`${account.name} ${STEPS[change].done}`)
      router.refresh()
    } catch (error) {
      if (error instanceof ApiError && error.status === 409) {
        toast.error(`${account.name} was changed by somebody else. The list is up to date now.`)
        router.refresh()
      } else {
        toast.error(reasonOf(error))
      }
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="flex flex-wrap gap-2">
      {NEXT[account.status].map((change) => {
        const { label, warning } = STEPS[change]
        return (
          <Button key={change} aria-label={`${label} ${account.name}`} variant={warning ? "danger" : "secondary"} disabled={busy}
            onClick={() => (warning ? setAsking(change) : send(change))}>
            {label}
          </Button>
        )
      })}
      {asking && (
        <ConfirmDialog open danger title={`${STEPS[asking].label} ${account.name}?`} text={STEPS[asking].warning}
          confirm={STEPS[asking].label} onConfirm={() => send(asking)} onClose={() => setAsking(null)} />
      )}
    </div>
  )
}
