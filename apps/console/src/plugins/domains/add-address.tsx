"use client"

import { useId, useRef, useState, type FormEvent, type ReactNode } from "react"

import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import type { Address } from "@/contract/domains"
import { api, reasonOf } from "@/lib/api-client"

/** Claims an address for an app. The records that prove it come back with the answer. */
export function AddAddress({
  project,
  env,
  app,
  onAdded,
  onClose,
  children,
}: {
  project: string
  env: string
  /** Null while none is chosen. */
  app: string | null
  onAdded: (address: Address) => void
  onClose?: () => void
  /** Questions that come before the address. */
  children?: ReactNode
}) {
  const id = useId()
  const sending = useRef(false)
  const [hostname, setHostname] = useState("")
  const [problem, setProblem] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  async function add(event: FormEvent) {
    event.preventDefault()
    if (sending.current) return
    if (!app) return setProblem("Choose the project and app that it opens.")
    // Pasted from the browser's address bar.
    const name = hostname.trim().toLowerCase().replace(/^https?:\/\//, "").replace(/\/.*$/, "")
    if (!name) return setProblem("Enter the domain, such as www.example.com.")
    sending.current = true
    setBusy(true)
    setProblem(null)
    try {
      onAdded(await api<Address>(
        `/console/projects/${encodeURIComponent(project)}/domains?${new URLSearchParams({ env })}`,
        { method: "POST", body: { app, hostname: name } },
      ))
    } catch (error) {
      setProblem(reasonOf(error))
    }
    sending.current = false
    setBusy(false)
  }

  return (
    <form noValidate onSubmit={add} className="grid gap-[18px]">
      {children}
      <div className="grid gap-1.5">
        <label htmlFor={`${id}-hostname`} className="font-medium">Domain</label>
        <Input
          id={`${id}-hostname`} value={hostname} autoFocus={!!onClose} autoComplete="off" autoCapitalize="none" spellCheck={false}
          inputMode="url" placeholder="www.example.com" aria-describedby={`${id}-help`}
          onChange={(event) => setHostname(event.target.value)}
        />
        <p id={`${id}-help`} className="text-[13px] text-muted-foreground">
          One you own. Next you get the DNS records that connect it.
        </p>
      </div>
      {problem && <p role="alert" className="wrap-anywhere text-status-err">{problem}</p>}
      <div className="flex gap-2">
        <Button type="submit" variant="primary" disabled={busy}>Add domain</Button>
        {onClose && <Button onClick={onClose}>Cancel</Button>}
      </div>
    </form>
  )
}
