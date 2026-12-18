"use client"

import { useState } from "react"
import { toast } from "sonner"

import { Button } from "@/components/ui/button"
import type { DatabaseConnection } from "@/contract/databases"
import { api, reasonOf } from "@/lib/api-client"

const HIDDEN = "••••••••••••"

/** Fetched only when asked for, and the password stays hidden until "Show password". */
export function ConnectionDetails({ id }: { id: string }) {
  const [details, setDetails] = useState<DatabaseConnection | null>(null)
  const [shown, setShown] = useState(false)
  const [busy, setBusy] = useState(false)

  async function load() {
    setBusy(true)
    try {
      setDetails(await api<DatabaseConnection>(`/databases/${encodeURIComponent(id)}/connection`))
    } catch (error) {
      toast.error(reasonOf(error))
    } finally {
      setBusy(false)
    }
  }

  async function copy(text: string, what: string) {
    await navigator.clipboard?.writeText(text)
    toast(`${what} copied.`)
  }

  if (!details) {
    return (
      <section aria-label="Connection">
        <Button disabled={busy} onClick={load}>Show connection details</Button>
      </section>
    )
  }
  const hide = (text: string) => (shown ? text : text.replace(details.password, HIDDEN))
  return (
    <section aria-labelledby="connection">
      <h3 id="connection" className="text-base font-semibold">Connection</h3>
      <p className="mt-1 text-muted-foreground">Apps of this project reach it at this address. It isn't reachable from the internet.</p>
      <dl className="mt-3 grid grid-cols-[max-content_minmax(0,1fr)] gap-x-6 gap-y-2">
        <dt className="text-muted-foreground">Address</dt>
        <dd className="wrap-anywhere">{`${details.host}:${details.port}`}</dd>
        {details.user && (<><dt className="text-muted-foreground">User</dt><dd className="wrap-anywhere">{details.user}</dd></>)}
        {details.user && (<><dt className="text-muted-foreground">Database</dt><dd className="wrap-anywhere">{details.database}</dd></>)}
        <dt className="text-muted-foreground">Password</dt>
        <dd className="wrap-anywhere">{shown ? details.password : HIDDEN}</dd>
        <dt className="text-muted-foreground">Connection string</dt>
        <dd className="wrap-anywhere">{hide(details.url)}</dd>
      </dl>
      <div className="mt-3 flex flex-wrap gap-2">
        <Button onClick={() => setShown(!shown)}>{shown ? "Hide password" : "Show password"}</Button>
        <Button onClick={() => copy(details.password, "Password")}>Copy password</Button>
        <Button onClick={() => copy(details.url, "Connection string")}>Copy connection string</Button>
      </div>
    </section>
  )
}
