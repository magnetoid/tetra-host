"use client"

import { useRouter } from "next/navigation"
import { useId, useState } from "react"
import { toast } from "sonner"

import { Button } from "@/components/ui/button"
import { ConfirmDialog } from "@/components/ui/confirm-dialog"
import { Select } from "@/components/ui/select"
import type { AccountRow } from "@/contract/accounts"
import type { TeamPlanInput } from "@/contract/platform"
import type { Plan } from "@/contract/usage"
import { api, reasonOf } from "@/lib/api-client"
import { ApiError } from "@/lib/errors"

const count = (n: number, one: string, many: string) => `${n === 0 ? "no" : n} ${n === 1 ? one : many}`
const about = (plan: Plan) =>
  `${plan.name}: ${count(plan.max_apps, "app", "apps")}, ${count(plan.max_mailboxes, "mailbox", "mailboxes")}`

type Account = Pick<AccountRow, "slug" | "name" | "plan_key">

/** `plans`: those an account can be put on. */
export function ChangePlan({ account, plans }: { account: Account; plans: Plan[] }) {
  const [open, setOpen] = useState(false)
  return (
    <>
      <Button aria-label={`Change plan of ${account.name}`} onClick={() => setOpen(true)}>Change plan</Button>
      {open && <Choice account={account} plans={plans} onClose={() => setOpen(false)} />}
    </>
  )
}

function Choice({ account, plans, onClose }: { account: Account; plans: Plan[]; onClose: () => void }) {
  const router = useRouter()
  const id = useId()
  const now = plans.some((plan) => plan.key === account.plan_key) ? account.plan_key : ""
  const [chosen, setChosen] = useState(now)
  const [busy, setBusy] = useState(false)
  /** Why it wasn't changed. `over`: only because the account has more than the plan allows. */
  const [problem, setProblem] = useState<{ text: string; over: boolean } | null>(null)

  async function send() {
    setBusy(true)
    try {
      await api(`/tenants/${account.slug}/plan`, {
        method: "PUT", body: { plan_key: chosen, even_if_over: problem?.over ?? false } satisfies TeamPlanInput,
      })
      toast(`${account.name} is on ${plans.find((plan) => plan.key === chosen)?.name} now`)
      onClose()
      router.refresh()
    } catch (error) {
      setProblem({ text: reasonOf(error), over: error instanceof ApiError && error.status === 409 })
      setBusy(false)
    }
  }

  return (
    <ConfirmDialog open title={`Change plan of ${account.name}`}
      text="The new limits count at once. Apps it already has keep their memory and vCPU."
      confirm={problem?.over ? "Change anyway" : "Change plan"} disabled={busy || chosen === now}
      onConfirm={send} onClose={onClose}>
      <label htmlFor={id} className="mt-4 mb-1.5 block text-[13px] font-medium">Plan</label>
      <Select id={id} className="w-full" value={chosen} disabled={busy}
        onChange={(event) => { setChosen(event.target.value); setProblem(null) }}>
        {now === "" && <option value="" disabled>Choose a plan</option>}
        {plans.map((plan) => <option key={plan.id} value={plan.key}>{about(plan)}</option>)}
      </Select>
      {problem && <p role="alert" className="mt-3 wrap-anywhere text-status-err">{problem.text}</p>}
    </ConfirmDialog>
  )
}
