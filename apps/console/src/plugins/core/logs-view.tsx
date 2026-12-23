"use client"

import { useEffect, useRef, useState } from "react"

import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Skeleton } from "@/components/ui/skeleton"
import type { Logs } from "@/contract/projects"
import { api, reasonOf } from "@/lib/api-client"
import { cn } from "@/lib/cn"

const READ_EVERY = 3000
const ERROR = /\b(error|exception|fatal|panic|traceback|critical|failed)\b/i

/** The newest lines an app wrote, read again every few seconds. */
export function LogsView({ path }: { path: string }) {
  const [lines, setLines] = useState<string[] | null>(null)
  const [problem, setProblem] = useState<string | null>(null)
  const [paused, setPaused] = useState(false)
  const [onlyErrors, setOnlyErrors] = useState(false)
  const [wanted, setWanted] = useState("")
  const box = useRef<HTMLDivElement>(null)
  const follow = useRef(true)

  useEffect(() => {
    if (paused) return
    let stopped = false
    let timer: ReturnType<typeof setTimeout>
    const read = async () => {
      // Nobody is looking at a page in the background.
      if (!document.hidden) {
        try {
          const next = await api<Logs>(path)
          if (stopped) return
          setLines(next.lines)
          setProblem(null)
        } catch (error) {
          if (stopped) return
          setProblem(reasonOf(error))
        }
      }
      timer = setTimeout(read, READ_EVERY)
    }
    void read()
    return () => {
      stopped = true
      clearTimeout(timer)
    }
  }, [path, paused])

  const text = wanted.trim().toLowerCase()
  const shown = lines?.filter((l) => (!onlyErrors || ERROR.test(l)) && l.toLowerCase().includes(text))
  useEffect(() => {
    if (follow.current && box.current) box.current.scrollTop = box.current.scrollHeight
  }, [shown?.length, lines])

  const empty = !lines
    ? problem ? "The logs couldn't be read." : "Loading"
    : lines.length === 0 ? "The app hasn't written anything yet." : shown?.length === 0 ? "No line matches." : null
  return (
    <section aria-label="Logs">
      <div className="mb-3.5 flex flex-wrap gap-2">
        <Input
          type="search"
          aria-label="Search the logs"
          placeholder="Search"
          value={wanted}
          onChange={(event) => setWanted(event.target.value)}
          className="flex-[1_1_180px]"
        />
        <Button aria-pressed={onlyErrors} onClick={() => setOnlyErrors(!onlyErrors)} className="aria-pressed:bg-selected">
          Only errors
        </Button>
        <Button onClick={() => setPaused(!paused)}>{paused ? "Continue" : "Pause"}</Button>
      </div>
      {problem && <p role="alert" className="mb-3 wrap-anywhere text-status-warn">{problem}</p>}
      <div
        ref={box}
        role="region"
        aria-label="Output"
        tabIndex={0}
        onScroll={({ currentTarget: el }) => {
          follow.current = el.scrollHeight - el.scrollTop - el.clientHeight < 24
        }}
        className="h-[60vh] min-h-80 overflow-auto rounded-lg bg-code p-4 font-mono text-[12.5px] leading-[1.7] wrap-anywhere whitespace-pre-wrap text-code-foreground"
      >
        {!lines && !problem && (
          <span aria-hidden="true" className="mb-3 grid gap-2.5 [--shimmer:rgb(255_255_255/9%)]">
            {["w-2/3", "w-1/2", "w-3/5", "w-2/5"].map((width) => <Skeleton key={width} className={`bg-white/8 ${width}`} />)}
          </span>
        )}
        {!lines && !problem ? <span className="sr-only">Loading</span> : empty ?? shown?.map((line, i) => (
          <div key={i} className={cn("min-h-[1.7em]", ERROR.test(line) && "text-code-error")}>{line}</div>
        ))}
      </div>
      <p className="mt-2 text-[13px] text-muted-foreground">
        {paused ? "Paused. New lines aren't shown." : "The newest 500 lines, read again every few seconds."}
      </p>
    </section>
  )
}
