"use client"

import { useRouter } from "next/navigation"
import { useId, useState, type FormEvent } from "react"
import { toast } from "sonner"

import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import type { Me } from "@/contract/account"
import { api, reasonOf } from "@/lib/api-client"

/** Your name and email. Another email needs your password, because whoever holds it can sign in. */
export function ProfileForm({ name, email }: { name: string; email: string }) {
  const router = useRouter()
  const id = useId()
  const [saved, setSaved] = useState({ name, email })
  const [typed, setTyped] = useState({ name, email, password: "" })
  const [busy, setBusy] = useState(false)
  const [problem, setProblem] = useState<string | null>(null)
  const newEmail = typed.email.trim().toLowerCase() !== saved.email
  const same = !newEmail && typed.name === saved.name

  async function save(event: FormEvent) {
    event.preventDefault()
    if (busy || same) return
    setBusy(true)
    setProblem(null)
    try {
      const me = await api<Me>("/account", {
        method: "PATCH",
        body: { full_name: typed.name, email: typed.email, ...(newEmail && { current_password: typed.password }) },
      })
      setSaved({ name: me.full_name, email: me.email })
      setTyped({ name: me.full_name, email: me.email, password: "" })
      toast("Changes saved")
      router.refresh()
    } catch (error) {
      setProblem(reasonOf(error))
    } finally {
      setBusy(false)
    }
  }

  return (
    <form noValidate onSubmit={save} className="grid max-w-[560px] gap-[18px]">
      <div className="grid gap-1.5">
        <label htmlFor={`${id}-name`} className="font-medium">Name</label>
        <Input
          id={`${id}-name`} autoComplete="name" value={typed.name} disabled={busy}
          onChange={(event) => setTyped({ ...typed, name: event.target.value })}
        />
      </div>
      <div className="grid gap-1.5">
        <label htmlFor={`${id}-email`} className="font-medium">Email</label>
        <Input
          id={`${id}-email`} type="email" autoComplete="email" value={typed.email} disabled={busy}
          aria-describedby={`${id}-email-help`}
          onChange={(event) => setTyped({ ...typed, email: event.target.value })}
        />
        <p id={`${id}-email-help`} className="text-[13px] text-muted-foreground">
          You sign in with it, and mail from the panel goes there.
        </p>
      </div>
      {newEmail && (
        <div className="grid gap-1.5">
          <label htmlFor={`${id}-password`} className="font-medium">Your current password</label>
          <Input
            id={`${id}-password`} type="password" autoComplete="current-password" value={typed.password} disabled={busy}
            aria-describedby={`${id}-password-help`}
            onChange={(event) => setTyped({ ...typed, password: event.target.value })}
          />
          <p id={`${id}-password-help`} className="text-[13px] text-muted-foreground">Only needed to change your email.</p>
        </div>
      )}
      {problem && <p role="alert" className="text-status-err">{problem}</p>}
      <div>
        <Button type="submit" variant="primary" disabled={same || busy || (newEmail && !typed.password)}>Save changes</Button>
      </div>
    </form>
  )
}
