"use client"

import { useEffect, useMemo, useRef, useState } from "react"

import { Alert } from "@/components/ui/alert"
import { Button } from "@/components/ui/button"
import { Select } from "@/components/ui/select"
import { Skeleton } from "@/components/ui/skeleton"
import type { Logs } from "@/contract/projects"
import { api, reasonOf } from "@/lib/api-client"
import { appRows, type LevelFilter } from "@/lib/log-lines"

import { LogPanel } from "@/components/project/log-panel"

/** How many lines are read, one step further each time older ones are asked for. The backend gives no more. */
const AMOUNTS = [500, 1500, 5000]
const PERIODS = { "": "Any time", "15m": "Last 15 minutes", "1h": "Last hour", "24h": "Last 24 hours" }

/** What an app writes, read again every few seconds. */
export function LogsView({ path, name = "logs", level }: { path: string; name?: string; level?: LevelFilter }) {
  const [logs, setLogs] = useState<{ url: string; given: Logs } | null>(null)
  const [problem, setProblem] = useState<string | null>(null)
  const [paused, setPaused] = useState(false)
  const [period, setPeriod] = useState("")
  const [step, setStep] = useState(0)
  const [container, setContainer] = useState("")
  const read = useRef("")

  const url = `${path}${path.includes("?") ? "&" : "?"}${new URLSearchParams({ lines: String(AMOUNTS[step]), ...(period && { period }) })}`
  useEffect(() => {
    // A pause stops new lines, not a different question.
    if (paused && read.current === url) return
    let stopped = false
    let timer: ReturnType<typeof setTimeout>
    const ask = async () => {
      // Nobody is looking at a page in the background.
      if (!document.hidden) {
        try {
          const given = await api<Logs>(url)
          if (stopped) return
          read.current = url
          setLogs({ url, given })
          setProblem(null)
          if (paused) return
        } catch (error) {
          if (stopped) return
          setProblem(reasonOf(error))
        }
      }
      timer = setTimeout(ask, step === 0 ? 3000 : 10_000)
    }
    void ask()
    return () => {
      stopped = true
      clearTimeout(timer)
    }
  }, [url, paused, step])

  const lines = logs?.given.lines
  const rows = useMemo(() => appRows(lines ?? []), [lines])
  const containers = [...new Set(rows.flatMap((r) => r.container || []))].sort()
  const loading = logs?.url !== url && !problem
  const most = step === AMOUNTS.length - 1
  return (
    <>
      {problem && <Alert tone="warn" live="alert" className="mb-3">{problem}</Alert>}
      <LogPanel
        label="Output"
        name={name}
        rows={rows}
        level={level}
        container={containers.includes(container) ? container : ""}
        className="h-[62vh] min-h-80"
        controls={
          <>
            <Select
              aria-label="From when"
              value={period}
              onChange={(event) => {
                setPeriod(event.target.value)
                setStep(0)
              }}
            >
              {Object.entries(PERIODS).map(([value, words]) => <option key={value} value={value}>{words}</option>)}
            </Select>
            {containers.length > 1 && (
              <Select aria-label="Container" value={container} onChange={(event) => setContainer(event.target.value)}>
                <option value="">All containers</option>
                {containers.map((one) => <option key={one}>{one}</option>)}
              </Select>
            )}
            <Button onClick={() => setPaused(!paused)}>{paused ? "Continue" : "Pause"}</Button>
          </>
        }
        before={
          logs?.given.more && (
            <div className="px-4 pb-2 font-sans text-[13px] text-code-muted">
              {most && !loading ? (
                "There are older lines, but no more than these can be shown."
              ) : (
                <button
                  type="button"
                  aria-disabled={loading}
                  onClick={() => !loading && setStep(step + 1)}
                  className="cursor-pointer rounded-md border border-white/20 px-2.5 py-1 text-code-foreground hover:bg-white/10 aria-disabled:cursor-default aria-disabled:opacity-70"
                >
                  {loading ? "Loading older lines" : "Load older lines"}
                </button>
              )}
            </div>
          )
        }
        empty={
          logs ? (period ? "Nothing was written in this time." : "The app hasn't written anything yet.")
          : problem ? "The logs couldn't be read."
          : (
            <>
              <span aria-hidden="true" className="mb-3 grid gap-2.5 [--shimmer:rgb(255_255_255/9%)]">
                {["w-2/3", "w-1/2", "w-3/5", "w-2/5"].map((width) => <Skeleton key={width} className={`bg-white/8 ${width}`} />)}
              </span>
              <span className="sr-only">Loading</span>
            </>
          )
        }
        note={paused ? "Paused. New lines aren't shown." : "Read again every few seconds."}
      />
    </>
  )
}
