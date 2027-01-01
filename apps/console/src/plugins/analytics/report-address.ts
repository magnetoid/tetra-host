import { NARROWS, type Narrow, type ReportPeriod } from "@/contract/analytics"

/** What is chosen on a page of Analytics. All of it is in the address. */
export type Chosen = { period: ReportPeriod; only: Partial<Record<Narrow, string>>; show?: string }

export function onlyOf(search: Record<string, string | undefined>): Chosen["only"] {
  return Object.fromEntries(NARROWS.flatMap((name) => (search[name] ? [[name, search[name]]] : [])))
}

export const isNarrowed = ({ only }: Pick<Chosen, "only">) => Object.keys(only).length > 0

/** `base`, which may have a query of its own, with what is chosen. The usual period is left out. */
export function reportAddress(base: string, { period, only, show }: Chosen): string {
  const query = new URLSearchParams({ ...(period !== "7d" && { period }), ...only, ...(show && { show }) }).toString()
  return query ? `${base}${base.includes("?") ? "&" : "?"}${query}` : base
}
