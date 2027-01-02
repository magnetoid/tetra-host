"use client"

import { useState, type FormEvent } from "react"

import { Problem } from "@/components/ui/alert"
import { Button } from "@/components/ui/button"
import { Field } from "@/components/ui/field"
import { Input } from "@/components/ui/input"
import { InputGroup } from "@/components/ui/input-group"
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
  /** Null when they aren't told what the account uses: then the backend says when it is too much. */
  usage: MailUsage | null
  onAdd: (body: NewMailboxBody) => Promise<void>
  onClose?: () => void
}) {
  const [domain, setDomain] = useState(first)
  const [local, setLocal] = useState("")
  const [name, setName] = useState("")
  const [size, setSize] = useState(String(usage ? firstSize(usage) : 3))
  const [password, setPassword] = useState({ make: true, typed: "" })
  const [problem, setProblem] = useState("")
  const [busy, setBusy] = useState(false)

  async function add(event: FormEvent) {
    event.preventDefault()
    setProblem("")
    const quota = Math.round(Number(size) * 1024)
    const left = usage && !usage.unlimited ? usage.storage_mb_limit - usage.storage_mb_used : Infinity
    if (quota > left) {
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
        <Field label="Domain">
          <Select value={domain} onChange={(e) => setDomain(e.target.value)}>
            {domains.map((d) => <option key={d}>{d}</option>)}
          </Select>
        </Field>
      )}
      <Field label="Address">
        <InputGroup end={`@${domain}`}>
          <Input required autoFocus autoComplete="off" value={local} onChange={(e) => setLocal(e.target.value)} />
        </InputGroup>
      </Field>
      <Field label="Name" optional>
        <Input autoComplete="off" value={name} onChange={(e) => setName(e.target.value)} />
      </Field>
      <Field label="Size in GB">
        <InputGroup end="GB" className="w-28">
          <Input type="number" min={0.1} step={0.1} required value={size} onChange={(e) => setSize(e.target.value)} />
        </InputGroup>
      </Field>
      <PasswordChoice value={password} onChange={setPassword} />
      <Problem>{problem}</Problem>
      <div className="flex flex-wrap gap-2">
        <Button type="submit" variant="primary" disabled={busy}>Add mailbox</Button>
        {onClose && <Button onClick={onClose}>Cancel</Button>}
      </div>
    </form>
  )
}
