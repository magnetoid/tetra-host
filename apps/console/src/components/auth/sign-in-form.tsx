"use client"

import { useRef, useState, type FormEvent } from "react"

import { Problem } from "@/components/ui/alert"
import { Button } from "@/components/ui/button"
import { CodeInput, isFullCode } from "@/components/ui/code-input"
import { Field } from "@/components/ui/field"
import { Input } from "@/components/ui/input"
import { leaveFor } from "@/lib/leave-for"

export function SignInForm({ next }: { next: string }) {
  const sending = useRef(false)
  const [busy, setBusy] = useState(false)
  const [needsCode, setNeedsCode] = useState(false)
  const [code, setCode] = useState("")
  const [withBackup, setWithBackup] = useState(false)
  const form = useRef<HTMLFormElement>(null)
  const [problem, setProblem] = useState<string | null>(null)

  async function signIn(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    // Nothing typed yet, such as an Enter out of habit after the last digit already sent it.
    if (sending.current || (needsCode && !code.trim())) return
    if (needsCode && !withBackup && !isFullCode(code)) return setProblem("The code has six digits.")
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
      else {
        setProblem(body?.detail ?? "Something went wrong. Try again.")
        if (!withBackup) setCode("")
      }
    } catch {
      setProblem("The server didn't answer. Check your connection and try again.")
    }
    sending.current = false
    setBusy(false)
  }

  return (
    // "post", so that a password can't end up in the address if this is sent before the script has loaded.
    <form ref={form} method="post" noValidate onSubmit={signIn} className="grid gap-[18px]">
      <Field label="Email" id="email">
        <Input name="email" type="email" autoComplete="username" autoFocus required />
      </Field>
      <Field label="Password" id="password">
        <Input name="password" type="password" autoComplete="current-password" required />
      </Field>
      {needsCode && (
        <div className="grid justify-items-start gap-2">
          {withBackup ? (
            <Field label="Backup code" id="code" className="w-full">
              <Input name="code" autoComplete="off" autoCapitalize="none" spellCheck={false} autoFocus value={code} onChange={(event) => setCode(event.target.value)} />
            </Field>
          ) : (
            <Field label="Code" id="code" help="From your authenticator app.">
              <CodeInput name="code" autoFocus value={code} onChange={setCode} onFull={() => form.current?.requestSubmit()} />
            </Field>
          )}
          <Button variant="link" onClick={() => (setWithBackup(!withBackup), setCode(""), setProblem(null))}>
            {withBackup ? "Use the app's code" : "Use a backup code"}
          </Button>
        </div>
      )}
      <Problem>{problem}</Problem>
      <Button type="submit" variant="primary" disabled={busy}>Sign in</Button>
    </form>
  )
}
