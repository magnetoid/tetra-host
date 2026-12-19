"use client"

import { useId, useState, type FormEvent } from "react"

import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Select } from "@/components/ui/select"
import type { MailUsage } from "@/contract/mail"

import { PasswordChoice } from "./password-choice"
import { firstSize, gb } from "./rules"

/** What is sent to `POST /mail/mailboxes`. */
export type NewMailboxBody = { local_part: string; domain: string; name: string; quota_mb: number; password: string }

/**
 * A new mailbox: its address on one of `domains`, a name, a size and a password. A size above what
 * the plan has left is refused here, before anything is sent. `onAdd` throws the server's refusal.
 */
export function MailboxForm({
  domains, domain: first, usage, onAdd, onClose,
}: {
  domains: string[]
  domain: string
  usage: MailUsage
  onAdd: (body: NewMailboxBody) => Promise<void>
  onClose?: () => void
}) {
  const id = useId()
  const [domain, setDomain] = useState(first)
  const [local, setLocal] = useState("")
  const [name, setName] = useState("")
  const [size, setSize] = useState(String(firstSize(usage)))
  const [password, setPassword] = useState({ make: true, typed: "" })
  const [problem, setProblem] = useState("")
  const [busy, setBusy] = useState(false)

  async function add(event: FormEvent) {
    event.preventDefault()
    setProblem("")
    const quota = Math.round(Number(size) * 1024)
    const left = usage.storage_mb_limit - usage.storage_mb_used
    if (!usage.unlimited && quota > left) {
      setProblem(`Your plan has ${gb(Math.max(0, left))} left for mailboxes. Choose a smaller size, or ask for a larger plan.`)
      return
    }
    setBusy(true)
    try {
      await onAdd({
        local_part: local.trim().toLowerCase(), domain, name: name.trim(), quota_mb: quota,
        password: password.make ? "" : password.typed,
      })
    } catch (error) {
      setProblem((error as Error).message)
      setBusy(false)
    }
  }

  return (
    <form aria-label="New mailbox" onSubmit={add} className="grid max-w-[560px] gap-3.5 rounded-lg border border-border p-4">
      {domains.length > 1 && (
        <div className="grid gap-1.5">
          <label htmlFor={`${id}-domain`} className="font-medium">Domain</label>
          <Select id={`${id}-domain`} value={domain} onChange={(e) => setDomain(e.target.value)}>
            {domains.map((d) => <option key={d}>{d}</option>)}
          </Select>
        </div>
      )}
      <div className="grid gap-1.5">
        <label htmlFor={`${id}-local`} className="font-medium">Address</label>
        <div className="flex items-center gap-2">
          <Input id={`${id}-local`} required autoFocus autoComplete="off" value={local} className="w-48" onChange={(e) => setLocal(e.target.value)} />
          <span className="text-muted-foreground wrap-anywhere">@{domain}</span>
        </div>
      </div>
      <div className="grid gap-1.5">
        <label htmlFor={`${id}-name`} className="font-medium">Name <span className="font-normal text-muted-foreground">(optional)</span></label>
        <Input id={`${id}-name`} autoComplete="off" value={name} onChange={(e) => setName(e.target.value)} />
      </div>
      <div className="grid gap-1.5">
        <label htmlFor={`${id}-size`} className="font-medium">Size in GB</label>
        <Input id={`${id}-size`} type="number" min={0.1} step={0.1} required value={size} className="w-28" onChange={(e) => setSize(e.target.value)} />
      </div>
      <PasswordChoice value={password} onChange={setPassword} />
      {problem && <p role="alert" className="text-status-err">{problem}</p>}
      <div className="flex flex-wrap gap-2">
        <Button type="submit" variant="primary" disabled={busy}>Add mailbox</Button>
        {onClose && <Button onClick={onClose}>Cancel</Button>}
      </div>
    </form>
  )
}
