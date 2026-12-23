import type { LogLine, Logs, LogsCard } from "@/contract/projects"

import { ok, refuse, type Answer } from "./answer"

/** One happening every four seconds, always the same at the same moment. */
const EVERY = 4
const PERIODS: Record<string, number> = { "15m": 15 * 60, "1h": 60 * 60, "24h": 24 * 60 * 60 }

/** What was written at a moment, as [container, level, text, follows]. */
function written(tick: number): [string, LogLine["level"], string, boolean?][] {
  if (tick % 61 === 0) {
    return [
      ["web-1", "error", "Error: the mail server didn't answer"],
      ["web-1", "error", "    at sendMail (/app/lib/mail.js:41:11)", true],
      ["web-1", "error", "    at async POST (/app/api/contact/route.js:12:3)", true],
    ]
  }
  if (tick % 23 === 0) return [["web-1", "warning", `Slow query: 1${tick % 10}20 ms for the menu`]]
  if (tick % 15 === 0) {
    return [["worker-1", "info", JSON.stringify({ level: "info", msg: "Newsletter sent", to: 40 + (tick % 9), seconds: 2 })]]
  }
  return [["web-1", "info", `GET ${["/", "/menu", "/contact"][tick % 3]} 200 in ${8 + (tick % 31)} ms`]]
}

function newest(project: string, now: Date, wanted: number, period: string | null): Logs {
  const last = Math.floor(now.getTime() / 1000 / EVERY)
  const first = period ? last - PERIODS[period] / EVERY : 0
  // Only one app of the samples has a second container.
  const alone = project !== "harbor-cafe"
  const lines: LogLine[] = []
  let tick = last
  for (; tick > first && lines.length < wanted; tick--) {
    const time = new Date(tick * EVERY * 1000).toISOString()
    const said = written(tick).map(([container, level, text, follows = false]) => ({
      time, container: alone ? "" : container, level, text, follows,
    }))
    lines.unshift(...said)
  }
  return { lines: lines.slice(-wanted), more: lines.length > wanted || tick > first }
}

export function logs(project: string, app: string, now: Date, lines: string | null, period: string | null): Answer {
  if (!app) return refuse(404, "App not found.")
  return ok(newest(project, now, Math.min(5000, Number(lines) || 500), period && period in PERIODS ? period : null) satisfies Logs)
}

export function logsCard(project: string, app: string | null, now: Date): LogsCard {
  if (!app) return { app, note: "Add an app first. This shows what it writes.", lines: [], errors: 0, checked: 0 }
  const { lines } = newest(project, now, 500, null)
  return {
    app, note: "", lines: lines.slice(-5), checked: lines.length,
    errors: lines.filter((l) => l.level === "error" && !l.follows).length,
  }
}
