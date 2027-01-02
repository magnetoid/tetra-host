"use client"

import { memo, useCallback, useLayoutEffect, useRef, useState, type KeyboardEvent, type ReactNode } from "react"

import { cn } from "@/lib/cn"
import { piecesOf, type LogRow } from "@/lib/log-lines"

const LOOKS = {
  error: "border-code-error bg-code-error/10 text-code-error",
  warning: "border-code-warn text-code-warn",
  info: "border-transparent",
}
const SAID = { error: "Error", warning: "Warning", info: "Line" }

const Line = memo(function Line({ row, wanted, wrap }: { row: LogRow; wanted: string; wrap: boolean }) {
  const { key, level, mark, container, text } = row
  return (
    <div
      data-line={key}
      className={cn("flex cursor-pointer gap-3 border-l-2 px-3.5 hover:bg-white/8", LOOKS[level], !wrap && "w-max min-w-full")}
    >
      <button
        type="button"
        tabIndex={-1}
        aria-label={`${SAID[level]}${mark && ` ${mark}`}, open: ${text.slice(0, 80)}`}
        className="shrink-0 cursor-pointer self-start text-code-muted outline-offset-[-2px] select-none"
      >
        {mark || "–"}
      </button>
      {container && <span className="max-w-32 shrink-0 truncate text-code-muted">{container}</span>}
      <span className={cn("min-h-[1.7em] flex-1", wrap ? "min-w-0 wrap-anywhere whitespace-pre-wrap" : "whitespace-pre")}>
        {piecesOf(text, wanted).map((piece, i) =>
          i % 2 ? <mark key={i} className="rounded-xs bg-code-warn text-code">{piece}</mark> : piece,
        )}
      </span>
    </div>
  )
})

/** Lines on a dark ground. It follows new ones until the person scrolls up, and then stays put. */
export function LogPane({
  label, rows, wanted = "", wrap = true, startAt, before, empty, className, onOpen,
}: {
  label: string
  rows: LogRow[]
  wanted?: string
  wrap?: boolean
  /** Key of the line to begin at, instead of the newest. */
  startAt?: string
  /** Above the oldest line. */
  before?: ReactNode
  /** Instead of lines. */
  empty?: ReactNode
  className?: string
  onOpen: (key: string) => void
}) {
  const box = useRef<HTMLDivElement>(null)
  const follow = useRef(true)
  // The line at the top of the pane, and where it was: it stays there when others come and go.
  const held = useRef<{ line: HTMLElement; top: number } | null>(null)
  const [atEnd, setAtEnd] = useState(true)

  const scrolled = useCallback(() => {
    const el = box.current
    if (!el) return
    follow.current = el.scrollHeight - el.scrollTop - el.clientHeight < 24
    setAtEnd(follow.current)
    const { left, top } = el.getBoundingClientRect()
    // Not right at the top: a day or a step can be there, and the button for older lines.
    const line = [40, 70, 100, 130]
      .map((down) => document.elementFromPoint?.(left + 24, top + down)?.closest<HTMLElement>("[data-line]"))
      .find((found) => found && el.contains(found))
    held.current = line ? { line, top: line.offsetTop - el.scrollTop } : null
  }, [])

  useLayoutEffect(() => {
    const el = box.current
    if (!el) return
    if (follow.current) {
      el.scrollTop = el.scrollHeight
    } else if (held.current && el.contains(held.current.line)) {
      el.scrollTop = held.current.line.offsetTop - held.current.top
    }
  }, [rows, wrap, className])

  useLayoutEffect(() => {
    const el = box.current
    const line = startAt && el?.querySelector<HTMLElement>(`[data-line="${CSS.escape(startAt)}"]`)
    if (!el || !line) return
    el.scrollTop = line.offsetTop - el.clientHeight / 3
    scrolled()
  }, [startAt, scrolled])

  function toEnd() {
    if (!box.current) return
    box.current.scrollTop = box.current.scrollHeight
    box.current.focus({ preventScroll: true })
    scrolled()
  }

  function open(target: EventTarget) {
    const line = (target as HTMLElement).closest<HTMLElement>("[data-line]")
    // Marking text to copy it isn't a click on the line.
    if (!line || window.getSelection()?.toString()) return
    line.querySelector("button")?.focus({ preventScroll: true })
    onOpen(line.dataset.line!)
  }

  /** From line to line with the arrows, so that Tab doesn't stop at every one. */
  function move(event: KeyboardEvent) {
    const step = { ArrowDown: 1, ArrowUp: -1 }[event.key]
    if (!step || !box.current) return
    const buttons = [...box.current.querySelectorAll<HTMLElement>("[data-line] > button")]
    const at = buttons.indexOf(document.activeElement as HTMLElement)
    const next = at < 0 ? buttons.at(-1) : buttons[at + step]
    if (!next) return
    event.preventDefault()
    next.focus()
  }

  return (
    <div className={cn("relative flex min-h-0 flex-col", className)}>
      <div
        ref={box}
        role="region"
        aria-label={label}
        tabIndex={0}
        onScroll={scrolled}
        onClick={(event) => open(event.target)}
        onKeyDown={move}
        className="relative min-h-0 flex-1 overflow-auto rounded-lg bg-code py-3 font-mono text-[12.5px] leading-[1.7] text-code-foreground [overflow-anchor:none]"
      >
        {before}
        {rows.length === 0 && <div className="px-4">{empty}</div>}
        {rows.map((row, i) => (
          <Headed key={row.key} head={row.group !== rows[i - 1]?.group ? row.group : undefined}>
            <Line row={row} wanted={wanted} wrap={wrap} />
          </Headed>
        ))}
      </div>
      {!atEnd && (
        <button
          type="button"
          onClick={toEnd}
          className="absolute bottom-4 left-1/2 h-8 -translate-x-1/2 animate-rise cursor-pointer rounded-full bg-primary px-3.5 text-[13px] font-medium text-primary-foreground shadow-lg"
        >
          Go to the end
        </button>
      )}
    </div>
  )
}

/** A line, with what begins at it above it. */
function Headed({ head, children }: { head?: string; children: ReactNode }) {
  return (
    <>
      {head && (
        <div className="sticky -top-3 left-0 z-10 w-full bg-code px-4 py-1.5 font-sans text-[12px] font-medium text-code-muted">{head}</div>
      )}
      {children}
    </>
  )
}
