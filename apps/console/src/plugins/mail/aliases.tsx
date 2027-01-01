"use client"

import { useState, type FormEvent } from "react"

import { Problem } from "@/components/ui/alert"
import { Button } from "@/components/ui/button"
import { ConfirmDialog } from "@/components/ui/confirm-dialog"
import { Field } from "@/components/ui/field"
import { Input } from "@/components/ui/input"
import { InputGroup } from "@/components/ui/input-group"
import type { MailAlias, MailDomainDetail } from "@/contract/mail"

import type { Send } from "./mail-domain"

/** Addresses that send their mail on to others. */
export function Aliases({ detail, canChange, send }: { detail: MailDomainDetail; canChange: boolean; send: Send }) {
  const [adding, setAdding] = useState(false)
  const [local, setLocal] = useState("")
  const [goto, setGoto] = useState("")
  const [problem, setProblem] = useState("")
  const [removing, setRemoving] = useState<MailAlias | null>(null)
  const { aliases, domain } = detail

  async function add(event: FormEvent) {
    event.preventDefault()
    setProblem("")
    const address = `${local.trim().toLowerCase()}@${domain}`
    const targets = goto.split(/[\s,]+/).filter(Boolean).join(",")
    try {
      await send("POST", "/mail/aliases", { address, goto: targets }, `${address} is added.`)
      setAdding(false)
      setLocal("")
      setGoto("")
    } catch (error) {
      setProblem((error as Error).message)
    }
  }

  async function remove() {
    const alias = removing!
    setRemoving(null)
    try {
      await send("DELETE", `/mail/aliases/${alias.id}`, undefined, `${alias.address} is deleted.`)
    } catch (error) {
      setProblem((error as Error).message)
    }
  }

  return (
    <section aria-labelledby="aliases">
      <div className="mb-3 flex flex-wrap items-center gap-2">
        <h2 id="aliases" className="mr-auto text-base font-semibold">Aliases</h2>
        {canChange && !adding && <Button onClick={() => setAdding(true)}>Add alias</Button>}
      </div>
      <p className="mb-3 text-muted-foreground">Mail to an alias goes on to the addresses it names.</p>
      {adding && (
        <form aria-label="New alias" onSubmit={add} className="mb-5 grid max-w-[560px] gap-3.5 rounded-lg border border-border p-4">
          <Field label="Alias">
            <InputGroup end={`@${domain}`}>
              <Input required autoFocus autoComplete="off" value={local} onChange={(e) => setLocal(e.target.value)} />
            </InputGroup>
          </Field>
          <Field label="Goes to" help="One address or more, with commas between them.">
            <Input required autoComplete="off" placeholder="ann@example.com, bob@example.com" value={goto} onChange={(e) => setGoto(e.target.value)} />
          </Field>
          <Problem>{problem}</Problem>
          <div className="flex flex-wrap gap-2">
            <Button type="submit" variant="primary">Add alias</Button>
            <Button onClick={() => setAdding(false)}>Cancel</Button>
          </div>
        </form>
      )}
      {aliases.length === 0 ? <p className="border-t border-border py-4">No aliases yet.</p> : (
        <ul aria-labelledby="aliases" className="border-t border-border">
          {aliases.map((a) => (
            <li key={a.id} className="flex flex-wrap items-center gap-x-4 gap-y-1 border-b border-border py-3">
              <div className="min-w-0 flex-[1_1_240px]">
                <div className="font-medium wrap-anywhere">{a.address}</div>
                <div className="text-[13px] wrap-anywhere text-muted-foreground">Goes to {a.goto.split(",").join(", ")}</div>
              </div>
              {canChange && <Button variant="danger" aria-label={`Delete ${a.address}`} onClick={() => setRemoving(a)}>Delete</Button>}
            </li>
          ))}
        </ul>
      )}
      {!adding && problem && <Problem className="mt-3">{problem}</Problem>}
      <ConfirmDialog
        open={removing !== null} danger title={`Delete ${removing?.address}?`}
        text="Mail sent to it is refused from then on." confirm="Delete"
        onConfirm={remove} onClose={() => setRemoving(null)}
      />
    </section>
  )
}
