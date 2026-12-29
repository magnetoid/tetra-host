import type { Item } from "@/contract/plugins"
import type { Part, Problem, ProjectDetail, ProjectProblem, ProjectSummary, Service } from "@/contract/projects"
import { formatDay, formatDayTime } from "@/lib/format"

import { placeOf } from "./service-page"

/** `live` is for what is under way. */
export type Tone = "ok" | "off" | "live" | "error"
/** One sentence about how something is, without its full stop. Those with an `href` say what is wrong, and lead to it. */
export type Words = { text: string; href?: string }
export type State = { tone: Tone; words: Words[] }

/** What has to be known to say how a service is. */
type How = Pick<Service, "kind" | "origin" | "state" | "busy" | "problems" | "everRan" | "liveSince">

const BUSY: Record<NonNullable<Service["busy"]>, string> = {
  restoring: "Being restored", starting: "Starting", deploying: "Deploying now",
}

export function toneOf({ busy, problems, state }: How): Tone {
  if (busy) return "live"
  if (problems.length > 0) return "error"
  return state === "running" ? "ok" : "off"
}

/** How it is, in the words that every screen uses. */
export function wordsOf(how: How): { text: string; problem?: Problem }[] {
  const { busy, problems, state, kind, everRan } = how
  if (busy) return [{ text: BUSY[busy] }]
  const wrong = problems.flatMap((problem) => [
    { text: inWords(problem), problem }, ...(problem.still ? [{ text: stillRuns(problem.at, problem.still) }] : []),
  ])
  if (state === "running") return wrong.length > 0 ? wrong : [{ text: running(how) }]
  // Why nothing of it runs says more than that it is stopped.
  if (whyNot(how)) return wrong
  if (kind === "app" && !everRan) return [...wrong, { text: "Nothing is live yet" }]
  return [{ text: state === "stopped" ? "Stopped" : "Can't be checked now" }, ...wrong]
}

/** What keeps all of it from running, such as that it keeps crashing. */
export const whyNot = ({ state, problems }: How): Problem | undefined =>
  state === "running" ? undefined : problems.find((p) => !p.deployment)

// Only an app from Git gets new versions, so only there the day says something.
const running = ({ origin, liveSince }: How) => (origin === "git" && liveSince ? `Live since ${formatDay(liveSince)}` : "Running")

const inWords = ({ what, at }: Problem) => (at ? `${what} ${formatDayTime(at)}` : what)

function stillRuns(at: string | null, still: string): string {
  const sameDay = at !== null && formatDay(at) === formatDay(still)
  return `The version from ${sameDay ? formatDayTime(still) : formatDay(still)} still runs`
}

export const small = (text: string) => text.charAt(0).toLowerCase() + text.slice(1)

/** How a service of a project is, with where each problem is told. */
export function stateOf(project: ProjectDetail, service: Service, pages: Item[]): State {
  return {
    tone: toneOf(service),
    words: wordsOf(service).map(({ text, problem }) => ({ text, href: (problem && placeOf(project, service, problem, pages)) ?? undefined })),
  }
}

/** How the main app of a project in a list is. A list only knows its deployments of the last weeks. */
export function mainAppOf({ state, busy, problems, deployments }: ProjectSummary): How {
  const live = deployments.flatMap((d) => d.liveAt ?? []).sort().at(-1) ?? null
  return {
    kind: "app", origin: "git", state: state === "live" ? "running" : state === "unknown" ? "unknown" : "stopped",
    busy, problems: problems.filter((p) => p.main), everRan: live !== null, liveSince: live,
  }
}

/** A problem of any service of a project, where the service isn't named beside it. */
export function problemOf(problem: ProjectProblem): string {
  const text = [inWords(problem), ...(problem.still ? [stillRuns(problem.at, problem.still)] : [])].join(". ")
  return `${problem.service}: ${small(text)}`
}

const PARTS: Record<Part["state"], [string, Tone]> = {
  running: ["Running", "ok"],
  crashing: ["Keeps crashing", "error"],
  paused: ["Stands still since its backup", "error"],
  failed: ["Stopped with an error", "error"],
  finished: ["Finished", "off"],
  stopped: ["Stopped", "off"],
  unknown: ["Can't be checked now", "off"],
}

/** How one of the containers of an app is. */
export function stateOfPart(state: Part["state"]): State {
  const [text, tone] = PARTS[state]
  return { tone, words: [{ text }] }
}
