"use client"

import { useRouter } from "next/navigation"
import { useRef, useState } from "react"
import { toast } from "sonner"

import { Button } from "@/components/ui/button"
import { ConfirmDialog } from "@/components/ui/confirm-dialog"
import type { Plan, PlanInput } from "@/contract/usage"
import { api, reasonOf } from "@/lib/api-client"
import { formatUsd } from "@/lib/format"

import { PlanForm } from "./plan-form"

const priceOf = ({ price_cents, currency }: Plan) =>
  currency === "usd" ? formatUsd(price_cents / 100) : `${(price_cents / 100).toFixed(2)} ${currency.toUpperCase()}`

/** 0 domains is no limit, and 0 of the rest is none, as the Usage page reads them. */
const holds = ({ max_apps: apps, max_domains: domains, max_mailboxes: mailboxes }: Plan) => [
  `${apps} ${apps === 1 ? "app" : "apps"}`,
  domains === 0 ? "any number of domains" : `${domains} ${domains === 1 ? "domain" : "domains"}`,
  mailboxes === 0 ? "no mailboxes" : `${mailboxes} ${mailboxes === 1 ? "mailbox" : "mailboxes"}`,
].join(", ")

export function PlansManager({ plans }: { plans: Plan[] }) {
  const router = useRouter()
  /** The id of the plan being changed, or "new". */
  const [open, setOpen] = useState<string | null>(null)
  /** The button to go back to once its form is closed. */
  const back = useRef<string | null>(null)
  const [archiving, setArchiving] = useState<Plan | null>(null)

  function close() {
    back.current = open
    setOpen(null)
  }

  const goBack = (id: string) => (button: HTMLButtonElement | null) => {
    if (!button || back.current !== id) return
    back.current = null
    button.focus()
  }

  function finish(text: string) {
    close()
    toast(text)
    router.refresh()
  }

  async function add(input: PlanInput) {
    await api("/plans", { method: "POST", body: input })
    finish(`${input.name} added`)
  }

  async function change(plan: Plan, { key: _key, ...input }: PlanInput) {
    await api(`/plans/${plan.id}`, { method: "PATCH", body: input })
    finish(`${input.name} saved`)
  }

  async function archive(plan: Plan) {
    setArchiving(null)
    try {
      await api(`/plans/${plan.id}/archive`, { method: "POST" })
      finish(`${plan.name} archived`)
    } catch (error) {
      toast.error(reasonOf(error))
    }
  }

  return (
    <div className="grid max-w-[760px] gap-4">
      {open === "new" ? (
        <PlanForm onSave={add} onCancel={close} />
      ) : (
        <div><Button ref={goBack("new")} onClick={() => setOpen("new")}>New plan</Button></div>
      )}
      {plans.length === 0 ? (
        <p className="text-muted-foreground">No plans yet. Add one so that new teams have limits.</p>
      ) : (
        <ul aria-label="Plans" className="divide-y divide-border border-y border-border">
          {plans.map((plan) => (
            <li key={plan.id} className="flex flex-wrap items-center gap-x-4 gap-y-2 py-3">
              {open === plan.id ? (
                <PlanForm plan={plan} onSave={(input) => change(plan, input)} onCancel={close} />
              ) : (
                <>
                  <div className="min-w-0 flex-1 basis-[220px]">
                    <p className="font-medium wrap-anywhere">
                      {plan.name} <span className="font-normal text-muted-foreground">{plan.key}</span>
                    </p>
                    <p className="text-[13px] text-muted-foreground">{holds(plan)}</p>
                    {plan.is_default && <p className="text-[13px] text-muted-foreground">New teams start on this plan.</p>}
                  </div>
                  <span className="tabular-nums">{priceOf(plan)}</span>
                  {plan.is_archived ? (
                    <span className="text-[13px] text-muted-foreground">Archived</span>
                  ) : (
                    <div className="flex gap-2">
                      <Button ref={goBack(plan.id)} aria-label={`Change ${plan.name}`} onClick={() => setOpen(plan.id)}>Change</Button>
                      {!plan.is_default && (
                        <Button variant="danger" aria-label={`Archive ${plan.name}`} onClick={() => setArchiving(plan)}>Archive</Button>
                      )}
                    </div>
                  )}
                </>
              )}
            </li>
          ))}
        </ul>
      )}
      {archiving && (
        <ConfirmDialog open danger title={`Archive ${archiving.name}?`} text="It can't be brought back here." confirm="Archive"
          onConfirm={() => archive(archiving)} onClose={() => setArchiving(null)} />
      )}
    </div>
  )
}
