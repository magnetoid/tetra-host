"use client"

import { useState } from "react"

import { Problem } from "@/components/ui/alert"
import { Button } from "@/components/ui/button"
import type { ErrorExplanation } from "@/contract/errors"
import { api, reasonOf } from "@/lib/api-client"

/** Asks what a crash likely means. The answer opens under the crash's row. */
export function ExplainError({ project, env, app, issue }: { project: string; env?: string; app: string; issue: string }) {
  const [answer, setAnswer] = useState<ErrorExplanation | null>(null)
  const [problem, setProblem] = useState("")
  const [busy, setBusy] = useState(false)
  const [open, setOpen] = useState(false)

  async function explain() {
    if (answer) return setOpen(!open)
    setBusy(true)
    setProblem("")
    const query = new URLSearchParams({ ...(env && env !== "production" && { env }), app })
    try {
      setAnswer(await api<ErrorExplanation>(
        `/console/projects/${encodeURIComponent(project)}/errors/${encodeURIComponent(issue)}/explain?${query}`,
      ))
      setOpen(true)
    } catch (error) {
      setProblem(reasonOf(error))
    } finally {
      setBusy(false)
    }
  }

  return (
    <>
      <Button className="h-8" onClick={explain} disabled={busy} aria-expanded={open}>
        {busy ? "Explaining…" : open ? "Hide" : "Explain"}
      </Button>
      <Problem className="basis-full text-[13px]">{problem}</Problem>
      {answer && open && (
        <div className="order-last basis-full border-t border-border pt-2.5 text-[13px]">
          <p>{answer.summary}</p>
          {answer.likelyCauses.length > 0 && (
            <>
              <h4 className="mt-2.5 font-semibold">Likely causes</h4>
              <ul aria-label="Likely causes" className="mt-1 list-disc pl-5">
                {answer.likelyCauses.map((c) => <li key={c}>{c}</li>)}
              </ul>
            </>
          )}
          {answer.suggestedFixes.length > 0 && (
            <>
              <h4 className="mt-2.5 font-semibold">How to fix it</h4>
              <ul aria-label="How to fix it" className="mt-1 list-disc pl-5">
                {answer.suggestedFixes.map((f) => <li key={f}>{f}</li>)}
              </ul>
            </>
          )}
          <p className="mt-2.5 text-muted-foreground">
            {answer.source === "ai" ? "Explained by AI." : "Explained by plain rules, without AI."} Check it against your code.
          </p>
        </div>
      )}
    </>
  )
}
