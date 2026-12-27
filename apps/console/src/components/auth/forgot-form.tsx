"use client"

import Link from "next/link"
import { useRef, useState, type FormEvent } from "react"

import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"

/** `signIn` is the way back, with where the person was going. */
export function ForgotForm({ signIn = "/auth/login" }: { signIn?: string }) {
  const sending = useRef(false)
  const [busy, setBusy] = useState(false)
  const [sent, setSent] = useState(false)
  const [problem, setProblem] = useState<string | null>(null)

  async function ask(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (sending.current) return
    sending.current = true
    setBusy(true)
    setProblem(null)
    const email = String(new FormData(event.currentTarget).get("email") ?? "").trim()
    try {
      const answer = await fetch("/api/session/forgot", {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ email }),
      })
      if (answer.status === 400) {
        const body = (await answer.json().catch(() => null)) as { detail?: string } | null
        setProblem(body?.detail ?? "Enter your email address.")
      } else if (answer.status >= 500) setProblem("The server didn't answer. Try again in a moment.")
      // The same words whether or not the address has an account.
      else setSent(true)
    } catch {
      setProblem("The server didn't answer. Check your connection and try again.")
    }
    sending.current = false
    setBusy(false)
  }

  if (sent) {
    return (
      <>
        <p role="status">If this address has an account, a link is on its way. It works for one hour.</p>
        <p className="mt-6"><Link href={signIn} className="text-link underline">Back to sign in</Link></p>
      </>
    )
  }
  return (
    <form method="post" noValidate onSubmit={ask} className="grid gap-[18px]">
      <p className="text-muted-foreground">Enter the address you sign in with, and we send you a link for a new password.</p>
      <div className="grid gap-1.5">
        <label htmlFor="email" className="font-medium">Email</label>
        <Input id="email" name="email" type="email" autoComplete="username" autoFocus required />
      </div>
      {problem && <p role="alert" className="text-status-err">{problem}</p>}
      <Button type="submit" variant="primary" disabled={busy}>Send the link</Button>
      <p><Link href={signIn} className="text-link underline">Back to sign in</Link></p>
    </form>
  )
}
