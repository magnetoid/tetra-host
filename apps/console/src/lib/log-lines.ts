import type { Deployment, LogLevel, LogLine, StepName } from "@/contract/projects"

import { formatSeconds } from "./format"

/** One line as the log pane shows it. */
export type LogRow = {
  /** The same line keeps its key when the log is read again. */
  key: string
  text: string
  level: LogLevel
  /** "10:00:01", or a build log's line number. */
  mark: string
  time?: string
  container?: string
  /** Shown above the first line that has it: a day, or a build step. */
  group?: string
  follows?: boolean
}

export type LevelFilter = "all" | "error" | "warning"

const day = new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "long", timeZone: "UTC" })

/** An app's lines. The same moment can have several, so those are counted. */
export function appRows(lines: LogLine[]): LogRow[] {
  const seen = new Map<string, number>()
  let group: string | undefined
  return lines.map(({ time, container, level, text, follows }) => {
    const base = `${time ?? "docker"} ${container}`
    const count = seen.get(base) ?? 0
    seen.set(base, count + 1)
    if (time) group = `${day.format(new Date(time))}, times in UTC`
    return {
      key: `${base} ${count}`, text, level, follows, container, group,
      time: time ?? undefined, mark: time ? time.slice(11, 19) : "",
    }
  })
}

export const STEPS: Record<StepName, string> = {
  code: "Get code", build: "Build", health: "Health check", live: "Go live",
  prepare: "Prepare", download: "Download", start: "Start", check: "Check",
}

const BAD = /^✗|\b(\w*error|\w*exception|fatal|panic|traceback|critical|failed)\b/i
const ODD = /^[⚠!] |\b(\w*warning|warn|deprecated)\b/i

/** A build log's lines, under the step that wrote them when the backend knows where each began. */
export function buildRows({ log, steps }: Pick<Deployment, "log" | "steps">): LogRow[] {
  if (!log) return []
  const begun = steps.filter((s) => typeof s.line === "number")
  return log.split("\n").map((text, i) => {
    // What comes before the first step belongs to it.
    const step = begun.findLast((s) => s.line! <= i) ?? begun[0]
    const took = step?.state === "done" && step.seconds !== null ? `, ${formatSeconds(step.seconds)}` : ""
    return {
      key: String(i), text, mark: String(i + 1), group: step && `${STEPS[step.name]}${took}`,
      level: BAD.test(text) ? "error" : ODD.test(text) ? "warning" : "info",
    }
  })
}

/** The first line that says what went wrong: in the step that failed, or anywhere. */
export function firstError({ status, steps }: Pick<Deployment, "status" | "steps">, rows: LogRow[]): string | undefined {
  if (status !== "error") return undefined
  const from = steps.find((s) => s.state === "failed")?.line ?? 0
  return rows.slice(from).find((r) => r.level === "error")?.key
}

const finder = (wanted: string) => new RegExp(wanted.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"), "gi")

export function filterRows(rows: LogRow[], { wanted, level, container }: { wanted: string; level: LevelFilter; container?: string }): LogRow[] {
  const find = wanted && new RegExp(finder(wanted).source, "i")
  return rows.filter(
    (r) =>
      (level === "all" || r.level === "error" || r.level === level) &&
      (!container || r.container === container) &&
      (!find || find.test(r.text)),
  )
}

/** The text in pieces. Every second one is a match. */
export function piecesOf(text: string, wanted: string): string[] {
  if (!wanted) return [text]
  const pieces: string[] = []
  let from = 0
  for (const found of text.matchAll(finder(wanted))) {
    pieces.push(text.slice(from, found.index), found[0])
    from = found.index + found[0].length
  }
  return [...pieces, text.slice(from)]
}

/** The line with its JSON laid out, or null when it has none. Words before the JSON are kept. */
export function laidOut(text: string): string | null {
  const from = text.search(/[{[]/)
  if (from < 0) return null
  try {
    const value: unknown = JSON.parse(text.slice(from))
    if (typeof value !== "object" || value === null || Object.keys(value).length === 0) return null
    const before = text.slice(0, from).trimEnd()
    return `${before && `${before}\n`}${JSON.stringify(value, null, 2)}`
  } catch {
    return null
  }
}

/** What a download holds. */
export function asFile(rows: LogRow[]): string {
  return rows.map((r) => [r.time, r.container, r.text].filter(Boolean).join(" ") + "\n").join("")
}
