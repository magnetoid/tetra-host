import { cache } from "react"

/** One "now" for everything drawn in a request. */
export const requestTime = cache(() => new Date())
