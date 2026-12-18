"use client"

import { useId, useState, type FormEvent } from "react"
import { toast } from "sonner"

import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Select } from "@/components/ui/select"
import type { DatabaseAction } from "@/contract/databases"
import { api, reasonOf } from "@/lib/api-client"

/** Writes a variable in an app of the environment that refers to this database. An app goes by its `ref`. */
export function UseInApp({ id, apps }: { id: string; apps: { name: string; ref: string }[] }) {
  const field = useId()
  const [app, setApp] = useState(apps[0].ref)
  const [key, setKey] = useState("DATABASE_URL")
  const [busy, setBusy] = useState(false)

  async function connect(event: FormEvent) {
    event.preventDefault()
    setBusy(true)
    try {
      const done = await api<DatabaseAction>(`/databases/${encodeURIComponent(id)}/link`, { method: "POST", body: { project: app, key } })
      toast(done.message)
    } catch (error) {
      toast.error(reasonOf(error))
    } finally {
      setBusy(false)
    }
  }

  return (
    <section aria-labelledby={`${field}-title`}>
      <h3 id={`${field}-title`} className="text-base font-semibold">Use in an app</h3>
      <p className="mt-1 text-muted-foreground">Adds a variable to the app that always holds this database's address. The app needs a new deployment to use it.</p>
      <form onSubmit={connect} className="mt-3 flex flex-wrap items-end gap-3">
        <label className="grid gap-1.5">
          App
          <Select value={app} onChange={(event) => setApp(event.target.value)}>
            {apps.map((a) => <option key={a.ref} value={a.ref}>{a.name}</option>)}
          </Select>
        </label>
        <label className="grid gap-1.5">
          Variable
          <Input value={key} onChange={(event) => setKey(event.target.value.toUpperCase())} />
        </label>
        <Button type="submit" disabled={busy || !key}>Connect</Button>
      </form>
    </section>
  )
}
