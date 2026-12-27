import type { TeamState } from "./platform"
import type { ProjectSummary } from "./projects"

/** Accounts, as platform admins see them. Field names are the backend's. */

/** One entry of `GET /admin/accounts`. */
export type AccountRow = {
  slug: string
  name: string
  status: TeamState
  /** Empty when it has no plan. */
  plan_key: string
  /** The panel's own account. */
  is_platform: boolean
  owners: { name: string; email: string }[]
  people: number
  projects: number
  /** The latest of its people. */
  last_sign_in: string | null
}

export type AccountPerson = { id: string; name: string; email: string; role: string; second_step: boolean; last_sign_in: string | null }
/** An invitation that wasn't used yet. It may have run out. */
export type AccountInvite = { id: string; email: string; role: string; expires_at: string }

/** A limit of null is no limit. `mailboxes` is null when the mail server didn't answer. */
export type AccountUse = {
  apps: number
  apps_limit: number | null
  domains: number
  domains_limit: number | null
  mailboxes: number | null
  mailboxes_limit: number | null
}

/** `GET /admin/accounts/{slug}`. */
export type AccountDetail = AccountRow & {
  /** Also that of the limits it has without a plan of its own. */
  plan_name: string
  team: AccountPerson[]
  invites: AccountInvite[]
  use: AccountUse
  project_list: ProjectSummary[]
}

/** `POST /admin/accounts`. Without a plan it gets the one new accounts start on. */
export type NewAccountInput = { name: string; owner_email: string; plan_key: string }
/** `POST /admin/accounts/{slug}/owner-link`. `accept_url` has no origin, and is answered only this once. */
export type OwnerLink = { email: string; accept_url: string; expires_at: string; emailed: boolean }
export type AccountMade = { account: AccountRow; link: OwnerLink }
