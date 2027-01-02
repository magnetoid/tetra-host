"use client"

import { Download, Maximize2, Minimize2, WrapText, type LucideIcon } from "lucide-react"
import { useEffect, useRef, useState, type ComponentProps, type ReactNode, type RefObject } from "react"

import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Select } from "@/components/ui/select"
import { cn } from "@/lib/cn"
import { asFile, filterRows, type LevelFilter, type LogRow } from "@/lib/log-lines"

import { LogLineDialog } from "./log-line-dialog"
import { LogPane } from "./log-pane"

const AROUND = 5

const number = new Intl.NumberFormat("en-GB")
const count = (n: number, one: string) => `${number.format(n)} ${one}${n === 1 ? "" : "s"}`

/** "500 lines, 2 errors and 1 warning", or "12 of 500 lines" after a search. A stack trace counts as one. */
function countOf(rows: LogRow[], all: number): string {
  const of = (level: LogRow["level"]) => rows.filter((r) => r.level === level && !r.follows).length
  const bad = [[of("error"), "error"], [of("warning"), "warning"]] as const
  const words = bad.filter(([n]) => n > 0).map(([n, one]) => count(n, one))
  const lines = rows.length < all ? `${number.format(rows.length)} of ${count(all, "line")}` : count(all, "line")
  return `${lines}${words.length ? `, ${words.join(" and ")}` : ""}`
}

/** A log with everything to find your way in it: search, levels, one line in full, a download, the full screen. */
export function LogPanel({
  label, rows, name, level: firstLevel = "all", container, startAt, before, empty, controls, note, className, inWindow,
}: {
  label: string
  rows: LogRow[]
  /** What a download is called, without its ending. */
  name: string
  level?: LevelFilter
  container?: string
  startAt?: string
  before?: ReactNode
  /** Instead of lines, when there are none at all. */
  empty: ReactNode
  /** More to choose, beside the search. */
  controls?: ReactNode
  /** Under the lines, after how many there are. */
  note?: string
  /** The height of the pane when it isn't as large as the screen. */
  className: string
  /** It is in a window already, so it can't fill the screen. */
  inWindow?: boolean
}) {
  const panel = useRef<HTMLDivElement>(null)
  const [wanted, setWanted] = useState("")
  const [level, setLevel] = useState(firstLevel)
  const [wrap, setWrap] = useState(true)
  const [full, setFull] = useState(false)
  // As it was when it was opened: the log goes on meanwhile.
  const [opened, setOpened] = useState<{ row: LogRow; around: LogRow[] } | null>(null)
  const opener = useRef<HTMLElement | null>(null)
  useAlone(panel, full, () => setFull(false))

  const shown = filterRows(rows, { wanted: wanted.trim(), level, container })

  function open(key: string) {
    const at = rows.findIndex((r) => r.key === key)
    if (at < 0) return
    opener.current = document.activeElement as HTMLElement | null
    setOpened({ row: rows[at], around: rows.slice(Math.max(0, at - AROUND), at + AROUND + 1) })
  }

  function download() {
    const link = document.createElement("a")
    link.href = URL.createObjectURL(new Blob([asFile(shown)], { type: "text/plain" }))
    link.download = `${name}.txt`
    link.click()
    URL.revokeObjectURL(link.href)
  }

  return (
    <div
      ref={panel}
      className={cn("flex min-w-0 flex-col", full && "fixed inset-0 z-30 bg-background p-3 wide:p-5")}
    >
      <div className="mb-3 flex flex-wrap gap-2">
        <Input
          type="search"
          aria-label="Search the log"
          placeholder="Search"
          value={wanted}
          onChange={(event) => setWanted(event.target.value)}
          className="flex-[1_1_180px]"
        />
        <Select aria-label="Which lines" value={level} onChange={(event) => setLevel(event.target.value as LevelFilter)}>
          <option value="all">All lines</option>
          <option value="warning">Errors and warnings</option>
          <option value="error">Only errors</option>
        </Select>
        {controls}
        <div className="flex gap-2">
          <IconButton icon={WrapText} label="Wrap long lines" aria-pressed={wrap} onClick={() => setWrap(!wrap)} />
          <IconButton icon={Download} label="Download these lines" disabled={shown.length === 0} onClick={download} />
          {!inWindow && (
            <IconButton icon={full ? Minimize2 : Maximize2} label="Full screen" aria-pressed={full} onClick={() => setFull(!full)} />
          )}
        </div>
      </div>
      <LogPane
        label={label}
        rows={shown}
        wanted={wanted.trim()}
        wrap={wrap}
        startAt={startAt}
        before={before}
        empty={rows.length === 0 ? empty : "No line matches."}
        className={full ? "flex-1" : className}
        onOpen={open}
      />
      {(rows.length > 0 || note) && (
        <p className="mt-2 text-[13px] text-muted-foreground">
          {[rows.length > 0 && `${countOf(shown, rows.length)}.`, note].filter(Boolean).join(" ")}
        </p>
      )}
      {opened && (
        <LogLineDialog
          {...opened}
          onClose={() => setOpened(null)}
          onClosed={() => {
            // The line may be gone by now.
            const back = opener.current?.isConnected ? opener.current : panel.current?.querySelector<HTMLElement>("[role=region]")
            back?.focus({ preventScroll: true })
          }}
        />
      )}
    </div>
  )
}

function IconButton({ icon: Icon, label, className, ...props }: { icon: LucideIcon; label: string } & ComponentProps<typeof Button>) {
  return (
    <Button aria-label={label} title={label} className={cn("w-9 px-0 aria-pressed:bg-selected", className)} {...props}>
      <Icon aria-hidden="true" className="size-4" />
    </Button>
  )
}

/** While it fills the screen, nothing behind it can be reached or scrolled. Escape ends it. */
function useAlone(ref: RefObject<HTMLElement | null>, on: boolean, end: () => void) {
  const latest = useRef(end)
  useEffect(() => {
    latest.current = end
  })
  useEffect(() => {
    if (!on || !ref.current) return
    const quiet: Element[] = []
    for (let el: Element = ref.current; el.parentElement && el !== document.body; el = el.parentElement) {
      for (const other of el.parentElement.children) {
        // Short messages are still read out.
        if (other === el || other.hasAttribute("inert") || other.matches("[aria-live], script, style")) continue
        other.setAttribute("inert", "")
        quiet.push(other)
      }
    }
    const { overflow } = document.documentElement.style
    document.documentElement.style.overflow = "hidden"
    const onKey = (event: KeyboardEvent) => {
      // Not when it closed something on top, such as an open line.
      if (event.key === "Escape" && !event.defaultPrevented) latest.current()
    }
    window.addEventListener("keydown", onKey)
    return () => {
      quiet.forEach((el) => el.removeAttribute("inert"))
      document.documentElement.style.overflow = overflow
      window.removeEventListener("keydown", onKey)
    }
  }, [ref, on])
}
