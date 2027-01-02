import type { Service } from "@/contract/projects"

import { whyNot } from "./service-state"

export type Action = "deploy" | "restart" | "stop" | "start" | "remove"
/**
 * Who asks, and where. Every member may deploy, except those who were only given a look. A preview follows its branch, so there is nothing else to do with it. `databases`: whether their
 * plugin is on, which is what does everything with a database.
 */
export type Rights = { preview: boolean; mayChange: boolean; mayDeploy: boolean; databases: boolean }

/** What this person can do with a service as it is now. */
export function actionsFor(service: Service, { preview, mayChange, mayDeploy, databases }: Rights): Action[] {
  const { kind, state, origin, everRan } = service
  if (kind === "database" && !databases) return []
  const deploy: Action[] = origin === "git" && mayDeploy ? ["deploy"] : []
  if (preview || !mayChange) return deploy
  if (!everRan) return [...deploy, "remove"]
  // What keeps crashing or stands still counts as stopped, but nobody stopped it.
  const stopped = state === "stopped" && !whyNot(service)
  const known: Action[] = stopped ? ["start"] : state === "unknown" ? ["restart", "stop", "start"] : ["restart", "stop"]
  return [...deploy, ...known, "remove"]
}

const OFF: Record<NonNullable<Service["busy"]>, string> = {
  deploying: "Off until its deployment has ended.",
  restoring: "Off until its data is restored.",
  starting: "Off until it has started.",
}

/** Why it can't be started, stopped or restarted now. */
export const offWhile = ({ busy }: Service): string | null => busy && OFF[busy]
