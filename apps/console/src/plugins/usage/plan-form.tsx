"use client"

import { useState, type FormEvent } from "react"

import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import type { Plan, PlanInput } from "@/contract/usage"
import { reasonOf } from "@/lib/api-client"
import { cn } from "@/lib/cn"

import { fromPlan, LABELS, NEW_PLAN, toInput, type PlanForm as Form } from "./numbers"

const TEXT: readonly string[] = ["key", "name", "description", "currency"]

/** A new plan, or a change of `plan`, whose key stays. `onSave` may fail: what was typed is kept. */
export function PlanForm({ plan, onSave, onCancel }: {
  plan?: Plan
  onSave: (input: PlanInput) => Promise<void>
  onCancel: () => void
}) {
  const [form, setForm] = useState<Form>(plan ? fromPlan(plan) : NEW_PLAN)
  const [problem, setProblem] = useState("")
  const [busy, setBusy] = useState(false)
  const fields = (Object.keys(LABELS) as (keyof Form)[]).filter((field) => !plan || field !== "key")

  async function save(event: FormEvent) {
    event.preventDefault()
    if (busy) return
    const input = toInput(form)
    if (typeof input === "string") return setProblem(input)
    setProblem("")
    setBusy(true)
    try {
      await onSave(input)
    } catch (error) {
      setProblem(reasonOf(error))
      setBusy(false)
    }
  }

  return (
    <form onSubmit={save} aria-label={plan ? `Change ${plan.name}` : "New plan"} className="grid w-full gap-4 py-3">
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-3">
        {fields.map((field, i) => (
          <label key={field} className={cn("grid min-w-0 content-start gap-1.5", field === "description" && "col-span-2")}>
            {LABELS[field]}
            <Input autoFocus={i === 0} inputMode={TEXT.includes(field) ? undefined : "decimal"} value={form[field]}
              onChange={(event) => setForm({ ...form, [field]: event.target.value })} />
          </label>
        ))}
      </div>
      {problem && <p role="alert" className="text-status-err">{problem}</p>}
      <div className="flex gap-2">
        <Button type="submit" variant="primary" disabled={busy}>Save</Button>
        <Button onClick={onCancel}>Cancel</Button>
      </div>
    </form>
  )
}
