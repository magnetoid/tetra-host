"use client"

import { useState, type FormEvent } from "react"

import { Button } from "@/components/ui/button"
import { Field } from "@/components/ui/field"
import { Textarea } from "@/components/ui/textarea"
import { api, reasonOf } from "@/lib/api-client"

/** One question to a model, with a short answer. */
export function TryModel({ id }: { id: string }) {
  const [text, setText] = useState("")
  const [answer, setAnswer] = useState<{ text: string; cost: number } | null>(null)
  const [problem, setProblem] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  async function ask(event: FormEvent) {
    event.preventDefault()
    if (busy) return
    if (!text.trim()) return setProblem("Write something first.")
    setBusy(true)
    setProblem(null)
    setAnswer(null)
    try {
      setAnswer(await api<{ text: string; cost: number }>("/console/llm-models/try", { method: "POST", body: { id, text } }))
    } catch (error) {
      setProblem(reasonOf(error))
    }
    setBusy(false)
  }

  return (
    <form noValidate onSubmit={ask} className="mt-5 grid gap-3 border-t border-border pt-4">
      <Field label="Try it" help="One question with a short answer. It is paid like any other." problem={problem}>
        <Textarea rows={2} maxLength={4000} value={text} onChange={(event) => setText(event.target.value)} />
      </Field>
      <div><Button type="submit" variant="primary" disabled={busy}>{busy ? "Asking…" : "Ask"}</Button></div>
      <div role="status">
        {answer && (
          <div className="rounded-lg bg-muted px-3 py-2.5">
            <p className="max-h-60 overflow-y-auto wrap-anywhere whitespace-pre-wrap">{answer.text || "It answered with nothing."}</p>
            <p className="mt-1.5 text-[13px] text-muted-foreground">{costOf(answer.cost)}</p>
          </div>
        )}
      </div>
    </form>
  )
}

const costOf = (cost: number) => (cost === 0 ? "It cost nothing." : cost < 0.01 ? "It cost less than a cent." : `It cost $${cost.toFixed(2)}.`)
