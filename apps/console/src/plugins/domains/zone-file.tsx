"use client"

import { useState, type ChangeEvent, type FormEvent } from "react"
import { toast } from "sonner"

import { Problem } from "@/components/ui/alert"
import { Button } from "@/components/ui/button"
import { Field } from "@/components/ui/field"
import { Input } from "@/components/ui/input"
import { Textarea } from "@/components/ui/textarea"
import { api, reasonOf } from "@/lib/api-client"

import { countRecords } from "./rules"

/** All records as one file, the way DNS providers hand them to each other. */
export function ZoneFile({
  base,
  domain,
  canChange,
  onImport,
  onClose,
}: {
  base: string
  domain: string
  canChange: boolean
  onImport: (bind: string) => Promise<string | null>
  onClose: () => void
}) {
  const [text, setText] = useState("")
  const [problem, setProblem] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const count = countRecords(text)

  async function download() {
    try {
      const { bind } = await api<{ bind: string }>(`${base}/export`)
      const address = URL.createObjectURL(new Blob([bind], { type: "text/plain" }))
      const link = Object.assign(document.createElement("a"), { href: address, download: `${domain}.txt` })
      link.click()
      URL.revokeObjectURL(address)
    } catch (error) {
      toast.error(reasonOf(error))
    }
  }

  async function pick(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0]
    if (file) setText(await file.text())
  }

  async function add(event: FormEvent) {
    event.preventDefault()
    if (busy || count === 0) return
    setBusy(true)
    setProblem(await onImport(text))
    setBusy(false)
  }

  return (
    <section aria-label="Zone file" className="mb-5 max-w-[640px] rounded-lg border border-border p-4">
      <p className="mb-3 text-muted-foreground">All records in one file, to keep or to take to another DNS provider.</p>
      <div className="flex gap-2">
        <Button onClick={download}>Download</Button>
        {!canChange && <Button onClick={onClose}>Close</Button>}
      </div>
      {canChange && (
        <form noValidate onSubmit={add} className="mt-5 grid gap-3.5 border-t border-border pt-4">
          <Field label="Add records from a file">
            <Input type="file" accept=".txt,.zone,.db,text/plain" onChange={pick} className="py-1.5 text-[13px] file:mr-3 file:border-0 file:bg-transparent file:font-medium file:text-foreground" />
          </Field>
          <Field label="Or paste it">
            <Textarea value={text} rows={6} onChange={(event) => setText(event.target.value)} />
          </Field>
          <p role="status" className="text-muted-foreground">
            {text.trim() === "" ? "Records that are here already stay as they are."
              : count === 0 ? "There are no records in this text."
              : `${count} ${count === 1 ? "record" : "records"} found. Records that are here already stay as they are.`}
          </p>
          <Problem>{problem}</Problem>
          <div className="flex gap-2">
            <Button type="submit" variant="primary" disabled={busy || count === 0}>
              {count === 0 ? "Add records" : `Add ${count} ${count === 1 ? "record" : "records"}`}
            </Button>
            <Button onClick={onClose}>Cancel</Button>
          </div>
        </form>
      )}
    </section>
  )
}
