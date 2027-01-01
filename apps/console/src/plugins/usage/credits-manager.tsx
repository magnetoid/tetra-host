"use client"

import { useRouter } from "next/navigation"
import { useState, type FormEvent } from "react"
import { toast } from "sonner"

import { Problem } from "@/components/ui/alert"
import { Button } from "@/components/ui/button"
import { ConfirmDialog } from "@/components/ui/confirm-dialog"
import { Input } from "@/components/ui/input"
import { InputGroup } from "@/components/ui/input-group"
import type { TeamCredit } from "@/contract/usage"
import { api, reasonOf } from "@/lib/api-client"
import { ApiError } from "@/lib/errors"
import { formatUsd } from "@/lib/format"

import { dollarsOf } from "./numbers"

export function CreditsManager({ teams }: { teams: TeamCredit[] }) {
  return (
    <ul aria-label="Teams' credit" className="divide-y divide-border border-y border-border">
      {teams.map((team) => <Row key={team.tenant_id} team={team} />)}
    </ul>
  )
}

function Row({ team }: { team: TeamCredit }) {
  const router = useRouter()
  const [typed, setTyped] = useState("")
  const [wrong, setWrong] = useState(false)
  const [asking, setAsking] = useState<number | null>(null)
  const [busy, setBusy] = useState(false)
  // Names aren't unique, and credit can't be taken back.
  const who = `${team.tenant_name} (${team.tenant_slug})`
  const problem = `credit-problem-${team.tenant_id}`

  function ask(event: FormEvent) {
    event.preventDefault()
    const amount = dollarsOf(typed)
    setWrong(amount === null)
    setAsking(amount)
  }

  async function add(amount_usd: number) {
    setAsking(null)
    setBusy(true)
    try {
      const { balance_usd } = await api<{ balance_usd: number }>("/billing/credits", {
        method: "POST", body: { tenant_id: team.tenant_id, amount_usd },
      })
      setTyped("")
      toast(`${who} now has ${formatUsd(balance_usd)}`)
      router.refresh()
    } catch (error) {
      if (error instanceof ApiError && error.status < 500) {
        toast.error(reasonOf(error))
      } else {
        // Without an answer the credit may still be there, and trying again would add it twice.
        toast.error("We don't know if the credit was added. Check the balance before you try again.")
        router.refresh()
      }
    } finally {
      setBusy(false)
    }
  }

  return (
    <li className="flex flex-wrap items-center gap-x-6 gap-y-2 py-3">
      <div className="min-w-0 flex-1 basis-[240px]">
        <p className="truncate font-medium">{team.tenant_name}</p>
        <p className="truncate text-[13px] text-muted-foreground">{team.tenant_slug}</p>
        <p className="flex flex-wrap gap-x-4 text-[13px] text-muted-foreground tabular-nums">
          <span>{`Balance ${formatUsd(team.balance_usd)}`}</span>
          <span>{`Spent in 30 days ${formatUsd(team.spend_30d_usd)}`}</span>
          <span>{`${team.requests_30d.toLocaleString("en-US")} ${team.requests_30d === 1 ? "call" : "calls"}`}</span>
        </p>
      </div>
      <form onSubmit={ask} className="flex items-center gap-2">
        <InputGroup start="$" className="w-28">
          <Input inputMode="decimal" aria-label={`Credit to add to ${who}, in dollars`} value={typed}
            aria-invalid={wrong || undefined} aria-describedby={wrong ? problem : undefined}
            onChange={(event) => { setTyped(event.target.value); setWrong(false) }} />
        </InputGroup>
        <Button type="submit" aria-label={`Add credit to ${who}`} disabled={busy}>Add credit</Button>
      </form>
      <Problem id={problem} className="basis-full text-[13px]">{wrong && "Type an amount above 0, in dollars and cents."}</Problem>
      {asking !== null && (
        <ConfirmDialog open title={`Add ${formatUsd(asking)} to ${who}?`}
          text="The team can spend it at once. It can't be taken back here." confirm="Add credit"
          onConfirm={() => add(asking)} onClose={() => setAsking(null)} />
      )}
    </li>
  )
}
