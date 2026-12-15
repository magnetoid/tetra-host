import { cache } from "react"

import { segmentOf, type Capabilities, type Item, type Place } from "@/contract/plugins"

import { api } from "./api-server"

/** What is on and what it adds, for the person asking. Read once per request. */
export const getCapabilities = cache(() => api<Capabilities>("/meta/capabilities"))

export function findItem(capabilities: Capabilities, place: Place, segment: string): Item | undefined {
  return capabilities.items[place].find((item) => segmentOf(item) === segment)
}
