"use client"

import { useId, useRef, useState, type FormEvent } from "react"

import { Problem } from "@/components/ui/alert"
import { Button } from "@/components/ui/button"
import { Field } from "@/components/ui/field"
import { Input } from "@/components/ui/input"
import { leaveFor } from "@/lib/leave-for"

export type AccountField = {
  name: string
  label: string
  type?: "text" | "email" | "password"
  autoComplete: string
  help?: string
  /** Filled in and not to be changed. */
  value?: string
}

/** Makes an account at `address`, which also signs in, and opens the panel. */
export function NewAccountForm({ address, fields, more, button }: {
  address: string
  fields: AccountField[]
  /** Sent along, such as the invitation. */
  more?: Record<string, string>
  button: string
}) {
  const id = useId()
  const sending = useRef(false)
  const [busy, setBusy] = useState(false)
  const [problem, setProblem] = useState<string | null>(null)
  const first = fields.find((f) => f.value === undefined)

  async function send(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (sending.current) return
    sending.current = true
    setBusy(true)
    setProblem(null)
    const typed = Object.fromEntries(new FormData(event.currentTarget))
    try {
      const answer = await fetch(address, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ ...typed, ...more }),
      })
      // The button stays off while the next page loads.
      if (answer.ok) return leaveFor("/projects")
      const body = (await answer.json().catch(() => null)) as { detail?: string } | null
      setProblem(body?.detail ?? "Something went wrong. Try again.")
    } catch {
      setProblem("The server didn't answer. Check your connection and try again.")
    }
    sending.current = false
    setBusy(false)
  }

  return (
    // "post", so that a password can't end up in the address if this is sent before the script has loaded.
    <form method="post" noValidate onSubmit={send} className="grid gap-[18px]">
      {fields.map(({ name, label, type = "text", autoComplete, help, value }) => (
        <Field key={name} label={label} help={help}>
          <Input
            name={name} type={type} autoComplete={autoComplete} required
            autoFocus={name === first?.name}
            {...(value === undefined ? {} : { value, readOnly: true })}
          />
        </Field>
      ))}
      <Problem>{problem}</Problem>
      <Button type="submit" variant="primary" disabled={busy}>{button}</Button>
    </form>
  )
}
