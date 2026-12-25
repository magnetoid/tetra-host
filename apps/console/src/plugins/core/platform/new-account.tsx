"use client"

import { useRouter } from "next/navigation"
import { useId, useState, type KeyboardEvent } from "react"

import { Button } from "@/components/ui/button"
import { ConfirmDialog } from "@/components/ui/confirm-dialog"
import { Input } from "@/components/ui/input"
import { Select } from "@/components/ui/select"
import type { AccountMade, NewAccountInput, OwnerLink } from "@/contract/accounts"
import type { Plan } from "@/contract/usage"
import { api, reasonOf } from "@/lib/api-client"

import { OwnerLinkShown } from "./owner-link-shown"

/** `plans` is empty when they can't be had. The account then gets the one new accounts start on. */
export function NewAccount({ plans }: { plans: Plan[] }) {
  const router = useRouter()
  const [open, setOpen] = useState(false)
  const [link, setLink] = useState<OwnerLink | null>(null)
  return (
    <>
      <Button variant="primary" onClick={() => setOpen(true)}>New account</Button>
      {open && <Form plans={plans} onClose={() => setOpen(false)} onMade={(made) => { setOpen(false); setLink(made.link) }} />}
      {link && <OwnerLinkShown link={link} onDone={() => { setLink(null); router.refresh() }} />}
    </>
  )
}

function Form({ plans, onClose, onMade }: { plans: Plan[]; onClose: () => void; onMade: (made: AccountMade) => void }) {
  const id = useId()
  const [name, setName] = useState("")
  const [email, setEmail] = useState("")
  const [plan, setPlan] = useState((plans.find((p) => p.is_default) ?? plans[0])?.key ?? "")
  const [busy, setBusy] = useState(false)
  const [problem, setProblem] = useState<string | null>(null)
  const ready = name.trim() !== "" && email.trim() !== "" && !busy

  async function make() {
    if (!ready) return
    setBusy(true)
    setProblem(null)
    try {
      onMade(await api<AccountMade>("/admin/accounts", {
        method: "POST", body: { name: name.trim(), owner_email: email.trim(), plan_key: plan } satisfies NewAccountInput,
      }))
    } catch (error) {
      setProblem(reasonOf(error))
      setBusy(false)
    }
  }
  const onKeyDown = (event: KeyboardEvent) => event.key === "Enter" && void make()

  return (
    <ConfirmDialog open title="New account" text="You get a link to send to its owner. They choose their own name and password."
      confirm="Make account" disabled={!ready} onConfirm={make} onClose={onClose}>
      <div className="mt-4 grid gap-4">
        <div className="grid gap-1.5">
          <label htmlFor={`${id}-name`} className="text-[13px] font-medium">Name</label>
          <Input id={`${id}-name`} value={name} maxLength={120} autoFocus autoComplete="off" onKeyDown={onKeyDown}
            onChange={(event) => setName(event.target.value)} />
        </div>
        {plans.length > 0 && (
          <div className="grid gap-1.5">
            <label htmlFor={`${id}-plan`} className="text-[13px] font-medium">Plan</label>
            <Select id={`${id}-plan`} value={plan} onChange={(event) => setPlan(event.target.value)}>
              {plans.map((p) => <option key={p.id} value={p.key}>{p.name}</option>)}
            </Select>
          </div>
        )}
        <div className="grid gap-1.5">
          <label htmlFor={`${id}-email`} className="text-[13px] font-medium">{"Owner's email"}</label>
          <Input id={`${id}-email`} type="email" value={email} autoComplete="off" spellCheck={false} onKeyDown={onKeyDown}
            onChange={(event) => setEmail(event.target.value)} />
        </div>
      </div>
      {problem && <p role="alert" className="mt-3 wrap-anywhere text-status-err">{problem}</p>}
    </ConfirmDialog>
  )
}
