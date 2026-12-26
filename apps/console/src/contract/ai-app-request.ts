import type { AiAppMay } from "./ai-apps"

/** `GET /console/ai-apps/request?…` with what the app sent along: what a person has to know before it connects. */
export type AiAppRequest = {
  /** What the app calls itself, and the website that vouches for it. */
  app: string
  host: string
  /** Where the answer goes, when that isn't the app's own website. */
  goesTo: string | null
  /** It goes to a program on the person's own computer. */
  local: boolean
  person: { id: string; email: string; team: string }
  /** A name that none of the person's AI apps has. */
  name: string
  may: AiAppMay[]
  /** Where "no" leads. */
  cancel: string
  problem: string | null
}

/** `POST /console/ai-apps/approve {query, personId, name, may}`: where to go back to. */
export type AiAppApproved = { address: string }
