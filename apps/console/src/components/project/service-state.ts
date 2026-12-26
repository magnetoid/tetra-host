import type { Service } from "@/contract/projects"
import { formatDay } from "@/lib/format"

const STATES: Record<Service["state"], string> = { running: "Running", stopped: "Stopped", unknown: "Unknown" }

/** How a service or one of its parts is, in a word. */
export const wordFor = (state: Service["state"]) => STATES[state]

/** What an app is up to. A new version on its way matters more than the old one still running. */
export function stateOf(service: Service): string {
  if (service.deploying) return "Deploying"
  if (service.crashing) return "Keeps crashing"
  return service.everRan ? wordFor(service.state) : "Not live yet"
}

/** The same with more words, where there is room for them. */
export function labelOf(service: Service): string {
  if (service.deploying) return "Deploying now"
  // Only an app from Git gets new versions, so only there the day says something.
  if (isWell(service) && service.origin === "git" && service.liveSince) return `Live since ${formatDay(service.liveSince)}`
  return stateOf(service)
}

export const isWell = (service: Service) => service.everRan && !service.crashing && service.state === "running"
