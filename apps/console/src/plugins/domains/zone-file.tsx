"use client"

import { useId, useState, type ChangeEvent, type FormEvent } from "react"
import { toast } from "sonner"

import { Button } from "@/components/ui/button"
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
  const id = useId()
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
          <div className="grid gap-1.5">
            <label htmlFor={`${id}-file`} className="font-medium">Add records from a file</label>
            <input id={`${id}-file`} type="file" accept=".txt,.zone,.db,text/plain" onChange={pick} className="max-w-full text-[13px]" />
          </div>
          <div className="grid gap-1.5">
            <label htmlFor={`${id}-text`} className="font-medium">Or paste it</label>
            <Textarea id={`${id}-text`} value={text} rows={6} onChange={(event) => setText(event.target.value)} />
          </div>
          <p role="status" className="text-muted-foreground">
            {text.trim() === "" ? "Records that are here already stay as they are."
              : count === 0 ? "There are no records in this text."
              : `${count} ${count === 1 ? "record" : "records"} found. Records that are here already stay as they are.`}
          </p>
          {problem && <p role="alert" className="wrap-anywhere text-status-err">{problem}</p>}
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
