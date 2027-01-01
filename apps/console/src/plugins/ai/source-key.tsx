"use client"

import { useRouter } from "next/navigation"
import { useState, type FormEvent } from "react"
import { toast } from "sonner"

import { Button } from "@/components/ui/button"
import { ConfirmDialog } from "@/components/ui/confirm-dialog"
import { Field } from "@/components/ui/field"
import { Input } from "@/components/ui/input"
import type { LlmSource } from "@/contract/llm-models"
import { api, reasonOf } from "@/lib/api-client"

/** The key that models are asked with. Only platform admins see this, and nobody sees the key again. */
export function SourceKey({ source }: { source: LlmSource | null }) {
  const router = useRouter()
  const [typing, setTyping] = useState(!source?.readable)
  const [key, setKey] = useState("")
  const [problem, setProblem] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [removing, setRemoving] = useState(false)

  async function save(event: FormEvent) {
    event.preventDefault()
    if (busy) return
    if (!key.trim()) return setProblem("Type the key.")
    setBusy(true)
    setProblem(null)
    try {
      await api<LlmSource>("/admin/ai/source", { method: "PUT", body: { key } })
      setKey("")
      setTyping(false)
      toast("The key works. Now switch on the models you want.")
      router.refresh()
    } catch (error) {
      setProblem(reasonOf(error))
    }
    setBusy(false)
  }

  async function remove() {
    setRemoving(false)
    setBusy(true)
    try {
      await api("/admin/ai/source", { method: "DELETE" })
      toast("The key is removed.")
      router.refresh()
    } catch (error) {
      toast.error(reasonOf(error))
    }
    setBusy(false)
  }

  return (
    <section aria-labelledby="source-key" className="rounded-2xl border border-border p-4">
      <h2 id="source-key" className="font-semibold">OpenRouter key</h2>
      {source && !typing ? (
        <div className="mt-1 flex flex-wrap items-center gap-3">
          <p className="mr-auto min-w-0 wrap-anywhere text-muted-foreground">
            Ends in <span className="font-mono">{source.ends_in}</span>
            {source.from_server ? ", from the server's settings. A key you enter here is used instead." : ". Only platform admins see this."}
          </p>
          <Button onClick={() => setTyping(true)} disabled={busy}>{source.from_server ? "Enter a key" : "Replace"}</Button>
          {!source.from_server && <Button variant="danger" onClick={() => setRemoving(true)} disabled={busy}>Remove</Button>}
        </div>
      ) : (
        <form noValidate onSubmit={save} className="mt-1 grid max-w-[560px] gap-[18px]">
          <p className="text-muted-foreground">
            {source && !source.readable
              ? "The key can't be read any more. Enter it again."
              : "Enter an ordinary API key and every model there is will be listed here. Nothing is switched on until you choose it."}
          </p>
          <Field label="API key" help="It is checked, kept encrypted and never shown again." problem={problem}>
            <Input type="password" autoComplete="off" spellCheck={false} value={key} onChange={(event) => setKey(event.target.value)} />
          </Field>
          <div className="flex flex-wrap gap-2">
            <Button type="submit" variant="primary" disabled={busy}>{busy ? "Checking…" : "Save key"}</Button>
            {source?.readable && <Button type="button" disabled={busy} onClick={() => (setTyping(false), setKey(""), setProblem(null))}>Cancel</Button>}
          </div>
        </form>
      )}
      <ConfirmDialog
        open={removing} title="Remove the key?" confirm="Remove key" danger onConfirm={remove} onClose={() => setRemoving(false)}
        text="No model answers without it. Which models are on is kept for the next key."
      />
    </section>
  )
}
