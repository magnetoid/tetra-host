"use client"

import { useState, type FormEvent } from "react"
import { toast } from "sonner"

import { Problem } from "@/components/ui/alert"
import { Button } from "@/components/ui/button"
import { Field } from "@/components/ui/field"
import { Input } from "@/components/ui/input"
import { api, reasonOf } from "@/lib/api-client"

const EMPTY = { current: "", next: "", again: "" }

export function PasswordForm() {
  const [typed, setTyped] = useState(EMPTY)
  const [busy, setBusy] = useState(false)
  const [problem, setProblem] = useState<string | null>(null)

  async function change(event: FormEvent) {
    event.preventDefault()
    if (busy) return
    if (typed.next !== typed.again) return setProblem("The new passwords are different.")
    setBusy(true)
    setProblem(null)
    try {
      await api("/account/password", { method: "POST", body: { current_password: typed.current, new_password: typed.next } })
      setTyped(EMPTY)
      toast("Password changed")
    } catch (error) {
      setProblem(reasonOf(error))
    } finally {
      setBusy(false)
    }
  }

  const field = (name: keyof typeof EMPTY, label: string, autoComplete: string) => (
    <Field label={label}>
      <Input
        type="password"
        autoComplete={autoComplete}
        value={typed[name]}
        onChange={(event) => setTyped({ ...typed, [name]: event.target.value })}
      />
    </Field>
  )
  return (
    <form noValidate onSubmit={change} className="grid max-w-[560px] gap-[18px]">
      {field("current", "Current password", "current-password")}
      {field("next", "New password", "new-password")}
      {field("again", "New password again", "new-password")}
      <p className="-mt-2 text-[13px] text-muted-foreground">
        At least 10 characters. A new password signs you out on every other device. Your API keys keep working until you
        end them.
      </p>
      <Problem>{problem}</Problem>
      <div>
        <Button type="submit" variant="primary" disabled={busy || !typed.current || !typed.next || !typed.again}>
          {busy ? "Changing…" : "Change password"}
        </Button>
      </div>
    </form>
  )
}
