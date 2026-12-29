"use client"

import { useRouter } from "next/navigation"
import { useId, useRef, useState, type FormEvent } from "react"
import { toast } from "sonner"

import { Button } from "@/components/ui/button"
import { ConfirmDialog } from "@/components/ui/confirm-dialog"
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from "@/components/ui/dropdown-menu"
import { Input } from "@/components/ui/input"
import { Switch } from "@/components/ui/switch"
import { Textarea } from "@/components/ui/textarea"
import type { Variable, Variables } from "@/contract/projects"
import { api, reasonOf } from "@/lib/api-client"
import { parseVariables, VARIABLE_NAME } from "@/lib/parse-variables"

import { ApplyChanges } from "./apply-changes"

type Change = { key: string; value: string; secret: boolean }
/** What is open: a new variable, many at once, or the one with this name. */
type Open = { what: "new" } | { what: "many" } | { what: "edit"; variable: Variable } | null

/** The variables of one app. Secret values never come back from the server, so they can only be replaced. */
export function VariablesEditor({ project, env, app, base, query, initial }: {
  project: string
  env: string
  app: string
  base: string
  query: string
  initial: Variables
}) {
  const router = useRouter()
  const [data, setData] = useState(initial)
  // What the page brings when it is read again counts. What is typed into an open form is the form's own, and stays.
  const [read, setRead] = useState(initial)
  if (read !== initial) {
    setRead(initial)
    setData(initial)
  }
  const { variables, readOnly, references, unreadable } = data
  const [open, setOpen] = useState<Open>(null)
  const [removing, setRemoving] = useState<string | null>(null)
  const edited = open?.what === "edit" ? open.variable : null
  // Somebody else may have deleted the one that is being edited. Its form stays, with what was typed.
  const gone = edited && !variables.some((v) => v.key === edited.key)
  const shown = gone ? [...variables, edited].sort((a, b) => (a.key < b.key ? -1 : 1)) : variables
  const sending = useRef(false)
  const heading = useRef<HTMLHeadingElement>(null)

  /** Null when it worked, else the reason why it didn't. */
  async function send(method: "PUT" | "DELETE", path: string, done: string, body?: object): Promise<string | null> {
    if (sending.current) return null
    sending.current = true
    try {
      setData(await api<Variables>(base + path + query, { method, body }))
      setOpen(null)
      toast(`${done} It counts from the next deployment.`)
      // A reading of the page that began before this brings what was there then, so another one follows it.
      router.refresh()
      return null
    } catch (error) {
      return reasonOf(error)
    } finally {
      sending.current = false
    }
  }

  async function readAgain(): Promise<Variables> {
    const now = await api<Variables>(base + query)
    setData(now)
    return now
  }

  const save = (changes: Change[]) =>
    send("PUT", "", changes.length === 1 ? `${changes[0].key} is saved.` : `${changes.length} variables are saved.`, {
      variables: changes,
    })

  async function remove() {
    const key = removing!
    const problem = await send("DELETE", `/${encodeURIComponent(key)}`, `${key} is deleted.`)
    setRemoving(null)
    if (problem) toast.error(problem)
  }

  return (
    <section aria-labelledby="variables">
      <div className="mb-3.5 flex flex-wrap items-center gap-2">
        <h2 id="variables" ref={heading} tabIndex={-1} className="mr-auto text-base font-semibold outline-none">Variables</h2>
        {!readOnly && (
          <>
            <Button onClick={() => setOpen({ what: "many" })}>Paste many</Button>
            <Button variant="primary" onClick={() => setOpen({ what: "new" })}>Add variable</Button>
          </>
        )}
      </div>
      <p className="mb-4 text-muted-foreground">
        {readOnly
          ? "A preview uses the variables of its app. Change them in Production. The preview gets changes with its next deployment."
          : "Your app reads these when it starts. Changes count from the next deployment."}
      </p>
      <ApplyChanges project={project} env={env} app={app} variables={data} readAgain={readAgain} onGone={() => heading.current?.focus()} />
      {open?.what === "new" && (
        <VariableForm references={references} taken={variables.map((v) => v.key)} onSave={save} onClose={() => setOpen(null)} />
      )}
      {open?.what === "many" && <PasteForm onSave={save} onClose={() => setOpen(null)} />}
      {variables.length === 0 && !open && <p>No variables yet.</p>}
      {shown.length > 0 && (
        <ul aria-labelledby="variables" className="border-t border-border">
          {shown.map((v) => (
            <li key={v.key} className="border-b border-border py-3">
              {edited?.key === v.key ? (
                <VariableForm variable={v} references={references} onSave={save} onClose={() => setOpen(null)} />
              ) : (
                <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
                  <div className="min-w-0 flex-[1_1_220px]">
                    <div className="font-mono text-[13px] font-medium wrap-anywhere">{v.key}</div>
                    {unreadable.includes(v.key) && !v.value ? (
                      <div className="text-[13px] text-status-err">Can't be read. Enter it again.</div>
                    ) : (
                      <div className="line-clamp-3 font-mono text-[13px] wrap-anywhere whitespace-pre-wrap text-muted-foreground">
                        {v.secret ? "Secret, not shown" : v.value || "Empty"}
                      </div>
                    )}
                  </div>
                  {!readOnly && (
                    <div className="flex gap-3">
                      <Button aria-label={`Edit ${v.key}`} onClick={() => setOpen({ what: "edit", variable: v })}>Edit</Button>
                      <Button variant="danger" aria-label={`Delete ${v.key}`} onClick={() => setRemoving(v.key)}>Delete</Button>
                    </div>
                  )}
                </div>
              )}
            </li>
          ))}
        </ul>
      )}
      <ConfirmDialog
        open={removing !== null}
        title={`Delete ${removing}?`}
        text="Your app no longer gets it from the next deployment."
        confirm="Delete"
        danger
        onConfirm={remove}
        onClose={() => setRemoving(null)}
      />
    </section>
  )
}

type FormProps = { onSave: (changes: Change[]) => Promise<string | null>; onClose: () => void }

function VariableForm({
  variable,
  references,
  taken = [],
  onSave,
  onClose,
}: FormProps & { variable?: Variable; references: Variables["references"]; taken?: string[] }) {
  const id = useId()
  const [key, setKey] = useState(variable?.key ?? "")
  const [value, setValue] = useState(variable?.value ?? "")
  const [secret, setSecret] = useState(variable?.secret ?? false)
  const [problem, setProblem] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  async function save(event: FormEvent) {
    event.preventDefault()
    const name = key.trim()
    if (!VARIABLE_NAME.test(name)) return setProblem("Use letters, digits and _ for the name, and don't start with a digit.")
    if (taken.includes(name)) return setProblem(`There is already a variable named ${name}. Edit that one.`)
    if (variable?.secret && !value) return setProblem("Type the new value. The old one can't be shown.")
    setBusy(true)
    setProblem(await onSave([{ key: name, value, secret }]))
    setBusy(false)
  }

  return (
    <form noValidate onSubmit={save} className="mb-4 grid gap-3.5 rounded-lg border border-border p-4">
      {variable ? (
        <p className="font-mono text-[13px] font-medium wrap-anywhere">{variable.key}</p>
      ) : (
        <div className="grid gap-1.5">
          <label htmlFor={`${id}-key`} className="font-medium">Name</label>
          <Input
            id={`${id}-key`} value={key} autoFocus autoComplete="off" spellCheck={false} className="font-mono text-[13px]"
            onChange={(event) => setKey(event.target.value)}
          />
        </div>
      )}
      <div className="grid gap-1.5">
        <label htmlFor={`${id}-value`} className="font-medium">{variable?.secret ? "New value" : "Value"}</label>
        <Textarea
          id={`${id}-value`} value={value} autoFocus={!!variable} autoComplete="off"
          onChange={(event) => setValue(event.target.value)}
        />
        {references.length > 0 && (
          <DropdownMenu>
            <DropdownMenuTrigger asChild>
              <Button className="justify-self-start">Use a service</Button>
            </DropdownMenuTrigger>
            <DropdownMenuContent align="start">
              {references.flatMap(({ service, fields }) =>
                fields.map((field) => (
                  <DropdownMenuItem key={`${service}.${field}`} onSelect={() => setValue(`${value}\${{${service}.${field}}}`)}>
                    {service} {field}
                  </DropdownMenuItem>
                )),
              )}
            </DropdownMenuContent>
          </DropdownMenu>
        )}
      </div>
      <SecretSwitch id={`${id}-secret`} checked={secret} onChange={setSecret} />
      <FormEnd problem={problem} busy={busy} label="Save" onClose={onClose} />
    </form>
  )
}

function PasteForm({ onSave, onClose }: FormProps) {
  const id = useId()
  const [text, setText] = useState("")
  const [secret, setSecret] = useState(true)
  const [problem, setProblem] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  async function save(event: FormEvent) {
    event.preventDefault()
    const { variables, problem } = parseVariables(text)
    if (problem || variables.length === 0) return setProblem(problem ?? "Paste at least one line, such as NAME=value.")
    setBusy(true)
    setProblem(await onSave(variables.map((v) => ({ ...v, secret }))))
    setBusy(false)
  }

  return (
    <form noValidate onSubmit={save} className="mb-4 grid gap-3.5 rounded-lg border border-border p-4">
      <div className="grid gap-1.5">
        <label htmlFor={`${id}-text`} className="font-medium">Paste your .env file</label>
        <Textarea
          id={`${id}-text`} value={text} rows={8} autoFocus placeholder="NAME=value"
          aria-describedby={`${id}-help`} onChange={(event) => setText(event.target.value)}
        />
        <p id={`${id}-help`} className="text-[13px] text-muted-foreground">
          One NAME=value on each line. A variable that is already there gets the new value.
        </p>
      </div>
      <SecretSwitch id={`${id}-secret`} checked={secret} onChange={setSecret} />
      <FormEnd problem={problem} busy={busy} label="Save all" onClose={onClose} />
    </form>
  )
}

function SecretSwitch({ id, checked, onChange }: { id: string; checked: boolean; onChange: (on: boolean) => void }) {
  return (
    <div className="flex items-center gap-2.5">
      <Switch id={id} checked={checked} onCheckedChange={onChange} />
      <label htmlFor={id}>Secret. Nobody can read it here after it is saved.</label>
    </div>
  )
}

function FormEnd({ problem, busy, label, onClose }: { problem: string | null; busy: boolean; label: string; onClose: () => void }) {
  return (
    <>
      {problem && <p role="alert" className="wrap-anywhere text-status-err">{problem}</p>}
      <div className="flex gap-2">
        <Button type="submit" variant="primary" disabled={busy}>{label}</Button>
        <Button onClick={onClose}>Cancel</Button>
      </div>
    </>
  )
}
