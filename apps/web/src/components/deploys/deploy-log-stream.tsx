"use client"

import { useEffect, useRef, useState } from "react"

import { withBase } from "@/lib/base-path"
import { cn } from "@/lib/utils"

type StreamPhase = "connecting" | "streaming" | "done" | "error"

function statusTone(status: string): string {
  const normalized = status.toLowerCase()
  if (/(error|fail)/.test(normalized)) return "border-status-err/25 bg-status-err/10 text-status-err"
  if (/ready/.test(normalized)) return "border-status-ok/25 bg-status-ok/10 text-status-ok"
  if (/(build|queue)/.test(normalized)) return "border-status-warn/25 bg-status-warn/10 text-status-warn"
  return "border-border bg-background text-muted-foreground"
}

/** Live SSE build-log view for a native (Tetra Engine) deployment.
 *  `log` events carry a raw line string. */
export function DeployLogStream({ deploymentId }: { deploymentId: string }) {
  const [lines, setLines] = useState<string[]>([])
  const [status, setStatus] = useState<string>("")
  const [phase, setPhase] = useState<StreamPhase>("connecting")
  const scrollRef = useRef<HTMLDivElement | null>(null)

  useEffect(() => {
    const source = new EventSource(withBase(`/api/stream/deploys/${deploymentId}/logs/stream`))

    source.addEventListener("status", (event) => {
      const data = JSON.parse((event as MessageEvent).data) as { status: string }
      setStatus(data.status)
      setPhase("streaming")
    })
    source.addEventListener("log", (event) => {
      const line = JSON.parse((event as MessageEvent).data) as string
      setLines((prev) => [...prev, line])
      setPhase("streaming")
    })
    source.addEventListener("done", (event) => {
      const data = JSON.parse((event as MessageEvent).data) as { status: string }
      setStatus(data.status)
      setPhase("done")
      source.close()
    })
    source.addEventListener("error", () => {
      setPhase((current) => (current === "done" ? current : "error"))
      source.close()
    })
    return () => source.close()
  }, [deploymentId])

  useEffect(() => {
    scrollRef.current?.scrollTo({ top: scrollRef.current.scrollHeight })
  }, [lines])

  return (
    <div className="space-y-2">
      <div className="flex items-center gap-2 text-xs">
        <span className={cn("rounded-full border px-2 py-0.5", statusTone(status))}>
          {status || "connecting…"}
        </span>
        {phase === "error" ? <span className="text-status-err">stream interrupted</span> : null}
      </div>
      <div
        ref={scrollRef}
        className="max-h-72 overflow-y-auto rounded-xl border border-border bg-code p-3 font-mono text-xs text-code-foreground"
      >
        {lines.length === 0 ? <span className="text-code-muted">waiting for build output…</span> : null}
        {lines.map((line, index) => (
          <div key={index}>{line}</div>
        ))}
      </div>
    </div>
  )
}
