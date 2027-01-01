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
    if (sending.current) return
    // After a refusal the places are empty, and an Enter out of habit must not hide why.
    if (needsCode && !code.trim()) return setProblem((now) => now ?? "Enter the code.")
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
        // Unless it was corrected meanwhile. Any other answer says nothing about the code.
        if (answer.status === 401 && !withBackup) setCode((now) => (now === typed.code ? "" : now))
      }
    } catch {
      setProblem("The server didn't answer. Check your connection and try again.")
    }
    sending.current = false
    setBusy(false)
  }

  function withAnother() {
    setWithBackup(!withBackup)
    setCode("")
    setProblem(null)
  }

  /** Another account may need no code. */
  function startAgain() {
    if (!needsCode) return
    setNeedsCode(false)
    setWithBackup(false)
    setCode("")
    setProblem(null)
  }

  return (
    // "post", so that a password can't end up in the address if this is sent before the script has loaded.
    <form ref={form} method="post" noValidate onSubmit={signIn} className="grid gap-[18px]">
      <Field label="Email" id="email">
        <Input name="email" type="email" autoComplete="username" autoFocus required onChange={startAgain} />
      </Field>
      <Field label="Password" id="password">
        <Input name="password" type="password" autoComplete="current-password" required onChange={startAgain} />
      </Field>
      {needsCode && (
        <div className="grid justify-items-start gap-2">
          {withBackup ? (
            <Field label="Backup code" id="code" className="w-full">
              <Input
                name="code" autoComplete="off" autoCapitalize="none" spellCheck={false} placeholder="12345-67890"
                autoFocus value={code} onChange={(event) => setCode(event.target.value)}
                // The start of it may be there already.
                onFocus={({ target }) => target.setSelectionRange(target.value.length, target.value.length)}
              />
            </Field>
          ) : (
            <Field label="Code" id="code" help="From your authenticator app.">
              <CodeInput
                name="code" autoFocus value={code} onChange={setCode} onFull={() => form.current?.requestSubmit()}
                onOther={(text) => { setWithBackup(true); setCode(text); setProblem(null) }}
              />
            </Field>
          )}
          <Button variant="link" disabled={busy} onClick={withAnother}>
            {withBackup ? "Use the app's code" : "Use a backup code"}
          </Button>
        </div>
      )}
      <Problem>{problem}</Problem>
      <Button type="submit" variant="primary" disabled={busy}>Sign in</Button>
    </form>
  )
}
