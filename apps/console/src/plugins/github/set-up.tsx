"use client"

import { useState, type FormEvent } from "react"

import { Problem } from "@/components/ui/alert"
import { Button } from "@/components/ui/button"
import { ConfirmDialog } from "@/components/ui/confirm-dialog"
import { Field } from "@/components/ui/field"
import { Input } from "@/components/ui/input"
import type { ToGitHub } from "@/contract/github"
import { api, reasonOf } from "@/lib/api-client"
import { leaveForGitHub } from "@/lib/leave-for"

/** `again`: it is set up already, and what depends on that. */
export function SetUp({ again }: { again?: { teams: number; apps: number } }) {
  const [organization, setOrganization] = useState("")
  const [busy, setBusy] = useState(false)
  const [asking, setAsking] = useState(false)
  const [open, setOpen] = useState(!again)
  const [problem, setProblem] = useState<string | null>(null)

  async function go() {
    setAsking(false)
    setBusy(true)
    setProblem(null)
    try {
      leaveForGitHub(await api<ToGitHub>("/admin/github/setup", {
        method: "POST", body: { organization: organization.trim(), replace: again !== undefined },
      }))
    } catch (error) {
      setProblem(reasonOf(error))
      setBusy(false)
    }
  }

  function submit(event: FormEvent) {
    event.preventDefault()
    if (again) setAsking(true)
    else void go()
  }

  if (!open) return <Button onClick={() => setOpen(true)}>Set up again…</Button>
  return (
    <form noValidate onSubmit={submit} className="grid max-w-[420px] gap-4">
      <Field label="Organization at GitHub" optional help="Who owns the panel's app there. Best your company's organization. Left empty, your own account owns it.">
        <Input value={organization} maxLength={39} autoComplete="off" spellCheck={false} onChange={(event) => setOrganization(event.target.value)} />
      </Field>
      <Problem>{problem}</Problem>
      <div>
        <Button type="submit" variant={again ? "danger" : "primary"} disabled={busy}>{again ? "Set up again" : "Set up GitHub"}</Button>
      </div>
      <ConfirmDialog
        open={asking} danger title="Set up GitHub again?" confirm="Set up again"
        text={`Every team loses its connection and has to connect again (${again?.teams} now). Their apps (${again?.apps}) go on running, but pushes aren't deployed until each app uses the new connection.`}
        onConfirm={() => void go()} onClose={() => setAsking(false)}
      />
    </form>
  )
}
