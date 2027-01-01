"use client"

import { useRouter } from "next/navigation"
import { useState, type FormEvent } from "react"
import { toast } from "sonner"

import { Problem } from "@/components/ui/alert"
import { Button } from "@/components/ui/button"
import { Field } from "@/components/ui/field"
import { Input } from "@/components/ui/input"
import type { Me } from "@/contract/account"
import { api, reasonOf } from "@/lib/api-client"

/** Your name and email. Another email needs your password, because whoever holds it can sign in. */
export function ProfileForm({ name, email }: { name: string; email: string }) {
  const router = useRouter()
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
      <Field label="Name">
        <Input
          autoComplete="name" value={typed.name} disabled={busy}
          onChange={(event) => setTyped({ ...typed, name: event.target.value })}
        />
      </Field>
      <Field label="Email" help="You sign in with it, and mail from the panel goes there.">
        <Input
          type="email" autoComplete="email" value={typed.email} disabled={busy}
          onChange={(event) => setTyped({ ...typed, email: event.target.value })}
        />
      </Field>
      {newEmail && (
        <Field label="Your current password" help="Only needed to change your email.">
          <Input
            type="password" autoComplete="current-password" value={typed.password} disabled={busy}
            onChange={(event) => setTyped({ ...typed, password: event.target.value })}
          />
        </Field>
      )}
      <Problem>{problem}</Problem>
      <div>
        <Button type="submit" variant="primary" disabled={same || busy || (newEmail && !typed.password)}>Save changes</Button>
      </div>
    </form>
  )
}
