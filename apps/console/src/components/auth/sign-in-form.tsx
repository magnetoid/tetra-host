"use client"

import { useRef, useState, type FormEvent } from "react"

import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { leaveFor } from "@/lib/leave-for"

export function SignInForm({ next }: { next: string }) {
  const sending = useRef(false)
  const [busy, setBusy] = useState(false)
  const [needsCode, setNeedsCode] = useState(false)
  const [problem, setProblem] = useState<string | null>(null)

  async function signIn(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (sending.current) return
    sending.current = true
    setBusy(true)
    setProblem(null)
    const typed = Object.fromEntries(new FormData(event.currentTarget))
    try {
      const answer = await fetch("/api/session", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(typed),
      })
      // The button stays off while the next page loads.
      if (answer.ok) return leaveFor(next)
      const body = (await answer.json().catch(() => null)) as { detail?: string; needsCode?: boolean } | null
      if (body?.needsCode && !needsCode) setNeedsCode(true)
      else setProblem(body?.detail ?? "Something went wrong. Try again.")
    } catch {
      setProblem("The server didn't answer. Check your connection and try again.")
    }
    sending.current = false
    setBusy(false)
  }

  return (
    // "post", so that a password can't end up in the address if this is sent before the script has loaded.
    <form method="post" noValidate onSubmit={signIn} className="grid gap-[18px]">
      <div className="grid gap-1.5">
        <label htmlFor="email" className="font-medium">Email</label>
        <Input id="email" name="email" type="email" autoComplete="username" autoFocus required />
      </div>
      <div className="grid gap-1.5">
        <label htmlFor="password" className="font-medium">Password</label>
        <Input id="password" name="password" type="password" autoComplete="current-password" required />
      </div>
      {needsCode && (
        <div className="grid gap-1.5">
          <label htmlFor="code" className="font-medium">Code</label>
          <Input id="code" name="code" autoComplete="one-time-code" autoFocus aria-describedby="code-help" required />
          <p id="code-help" className="text-[13px] text-muted-foreground">
            From your authenticator app, or one of your backup codes.
          </p>
        </div>
      )}
      {problem && <p role="alert" className="text-status-err">{problem}</p>}
      <Button type="submit" variant="primary" disabled={busy}>Sign in</Button>
    </form>
  )
}
