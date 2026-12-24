import type { Service } from "@/contract/projects"

const STATES: Record<Service["state"], string> = { running: "Running", stopped: "Stopped", unknown: "Unknown" }

/** How a service or one of its parts is, in a word. */
export const wordFor = (state: Service["state"]) => STATES[state]

/** What an app is up to. A new version on its way matters more than the old one still running. */
export function stateOf(service: Service): string {
  if (service.deploying) return "Deploying"
  return service.everRan ? wordFor(service.state) : "Not live yet"
}

export const isWell = (service: Service) => service.everRan && service.state === "running"
