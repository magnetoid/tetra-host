"use client"

import * as Dialog from "@radix-ui/react-dialog"
import { useEffect, useId, useState, type FormEvent } from "react"
import { toast } from "sonner"

import { Button } from "@/components/ui/button"
import { useGoBack } from "@/components/ui/go-back"
import { Input } from "@/components/ui/input"
import type { AppPassword, AppPasswordMade } from "@/contract/mail"
import { api, reasonOf } from "@/lib/api-client"

import { ShownOnce } from "./shown-once"

/**
 * Passwords for one mail app each, so that a lost phone costs only its own. Each is shown once,
 * when it is made.
 */
export function AppPasswords({ mailbox, onClose }: { mailbox: string; onClose: () => void }) {
  const id = useId()
  const base = `/mail/mailboxes/${encodeURIComponent(mailbox)}/app-passwords`
  const goBack = useGoBack()
  const [list, setList] = useState<AppPassword[] | null>(null)
  const [name, setName] = useState("")
  const [made, setMade] = useState<AppPasswordMade | null>(null)
  const [problem, setProblem] = useState("")

  const read = () => api<AppPassword[]>(base).then(setList, (error) => setProblem(reasonOf(error)))
  useEffect(() => {
    void read()
    // Read once, when it opens.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  async function add(event: FormEvent) {
    event.preventDefault()
    setProblem("")
    try {
      setMade(await api<AppPasswordMade>(base, { method: "POST", body: { app_name: name.trim() } }))
      setName("")
      await read()
    } catch (error) {
      setProblem(reasonOf(error))
    }
  }

  async function remove(app: AppPassword) {
    try {
      await api(`${base}/${app.id}`, { method: "DELETE" })
      toast(`The password for ${app.name} is deleted. That app can't sign in with it any more.`)
      await read()
    } catch (error) {
      setProblem(reasonOf(error))
    }
  }

  if (made) return <ShownOnce title={`The password for ${made.app_name}`} password={made.password} onClose={() => setMade(null)} />
  return (
    <Dialog.Root open onOpenChange={(next) => !next && onClose()}>
      <Dialog.Portal>
        <Dialog.Overlay className="fixed inset-0 z-40 bg-scrim fade-in-out" />
        <Dialog.Content {...goBack} className="pop-in-out fixed top-1/2 left-1/2 z-50 max-h-[calc(100dvh-32px)] w-[calc(100vw-32px)] max-w-[480px] -translate-x-1/2 -translate-y-1/2 overflow-y-auto rounded-3xl border border-border bg-popover p-5 text-popover-foreground shadow-lg outline-none">
          <Dialog.Title className="text-base font-semibold wrap-anywhere">App passwords of {mailbox}</Dialog.Title>
          <Dialog.Description className="mt-1.5 text-muted-foreground">
            One for each mail app, so that you can stop one app without changing the mailbox's password.
          </Dialog.Description>
          {list === null ? <p className="mt-4">{problem || "Reading…"}</p> : list.length === 0 ? (
            <p className="mt-4">None yet.</p>
          ) : (
            <ul aria-label="App passwords" className="mt-4 border-t border-border">
              {list.map((app) => (
                <li key={app.id} className="flex items-center gap-3 border-b border-border py-2.5">
                  <span className="min-w-0 flex-1 wrap-anywhere">{app.name}</span>
                  <Button variant="danger" aria-label={`Delete the password for ${app.name}`} onClick={() => remove(app)}>Delete</Button>
                </li>
              ))}
            </ul>
          )}
          <form onSubmit={add} className="mt-4 flex flex-wrap items-end gap-2">
            <div className="grid min-w-0 flex-1 gap-1.5">
              <label htmlFor={id} className="font-medium">App</label>
              <Input id={id} required maxLength={100} placeholder="Phone" value={name} onChange={(e) => setName(e.target.value)} />
            </div>
            <Button type="submit">Make a password</Button>
          </form>
          {problem && list !== null && <p role="alert" className="mt-3 text-status-err">{problem}</p>}
          <div className="mt-5 flex justify-end"><Button onClick={onClose}>Close</Button></div>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  )
}
