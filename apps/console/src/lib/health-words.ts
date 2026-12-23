import type { Health } from "@/contract/platform"

/** What a part of the platform is doing, on the status page and in Platform admin. */
export const HEALTH: Record<Health["components"][number]["status"], string> = {
  operational: "Working", degraded: "Slow or failing", down: "Down",
}
