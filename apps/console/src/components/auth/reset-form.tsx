"use client"

import Link from "next/link"
import { useEffect, useRef, useState, type FormEvent } from "react"

import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"

const GONE = "This link doesn't work any more. Ask for a new one."
const LENGTH = 10

const AskAgain = () => <Link href="/auth/forgot" className="text-link underline">Ask for a new link</Link>

export function ResetForm() {
  const sending = useRef(false)
  /** What the link carries after its #. Undefined until it is read; empty when there is none. */
  const [token, setToken] = useState<string>()
  const [busy, setBusy] = useState(false)
  const [done, setDone] = useState(false)
  const [problem, setProblem] = useState<string | null>(null)

  /** Read once: in development React runs the effect twice, and the second time the address is already clean. */
  const carried = useRef<string>(undefined)

  useEffect(() => {
    if (carried.current === undefined) {
      carried.current = window.location.hash.slice(1)
      // Out of the address at once: it must not stay in the history of the browser or be copied by mistake.
      if (carried.current) window.history.replaceState(null, "", window.location.pathname)
    }
    setToken(carried.current)
  }, [])

  async function change(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (sending.current) return
    const typed = new FormData(event.currentTarget)
    const password = String(typed.get("password") ?? "")
    if (password.length < LENGTH) return setProblem(`Use at least ${LENGTH} characters for the password.`)
    if (password !== typed.get("again")) return setProblem("The two passwords aren't the same.")
    sending.current = true
    setBusy(true)
    setProblem(null)
    try {
      const answer = await fetch("/api/session/reset", {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ token, password }),
      })
      if (answer.ok) setDone(true)
      else {
        const body = (await answer.json().catch(() => null)) as { detail?: string } | null
        setProblem(body?.detail ?? "Something went wrong. Try again.")
      }
    } catch {
      setProblem("The server didn't answer. Check your connection and try again.")
    }
    sending.current = false
    setBusy(false)
  }

  if (token === undefined) return null
  if (done) {
    return (
      <>
        <p role="status">Your password is changed.</p>
        <p className="mt-3 text-muted-foreground">Every sign-in from before has ended, and so have your API keys and the connections of your AI apps.</p>
        <p className="mt-6"><Link href="/auth/login" className="text-link underline">Sign in</Link></p>
      </>
    )
  }
  if (!token) {
    return (
      <>
        <p>{GONE}</p>
        <p className="mt-6"><AskAgain /></p>
      </>
    )
  }
  return (
    <form method="post" noValidate onSubmit={change} className="grid gap-[18px]">
      <div className="grid gap-1.5">
        <label htmlFor="password" className="font-medium">New password</label>
        <Input id="password" name="password" type="password" autoComplete="new-password" autoFocus required aria-describedby="password-help" />
        <p id="password-help" className="text-[13px] text-muted-foreground">At least {LENGTH} characters.</p>
      </div>
      <div className="grid gap-1.5">
        <label htmlFor="again" className="font-medium">The same password again</label>
        <Input id="again" name="again" type="password" autoComplete="new-password" required />
      </div>
      {problem && <p role="alert" className="text-status-err">{problem}</p>}
      <Button type="submit" variant="primary" disabled={busy}>Change password</Button>
      {problem === GONE && <p><AskAgain /></p>}
    </form>
  )
}
