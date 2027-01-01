"use client"

import { useEffect, useState, type FormEvent } from "react"
import { toast } from "sonner"

import { Problem } from "@/components/ui/alert"
import { Button } from "@/components/ui/button"
import { Dialog } from "@/components/ui/dialog"
import { Field } from "@/components/ui/field"
import { Input } from "@/components/ui/input"
import type { AppPassword, AppPasswordMade } from "@/contract/mail"
import { api, reasonOf } from "@/lib/api-client"

import { ShownOnce } from "./shown-once"

/**
 * Passwords for one mail app each, so that a lost phone costs only its own. Each is shown once,
 * when it is made.
 */
export function AppPasswords({ mailbox, onClose }: { mailbox: string; onClose: () => void }) {
  const base = `/mail/mailboxes/${encodeURIComponent(mailbox)}/app-passwords`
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
    <Dialog
      open size="middle" title={`App passwords of ${mailbox}`} onClose={onClose}
      text="One for each mail app, so that you can stop one app without changing the mailbox's password."
      footer={<Button onClick={onClose}>Close</Button>}
    >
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
        <Field label="App" className="flex-1">
          <Input required maxLength={100} placeholder="Phone" value={name} onChange={(e) => setName(e.target.value)} />
        </Field>
        <Button type="submit">Make a password</Button>
      </form>
      {problem && list !== null && <Problem className="mt-3">{problem}</Problem>}
    </Dialog>
  )
}
