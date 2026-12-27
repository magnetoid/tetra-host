/**
 * `GET /console/activity`: what happened in the team, or in `?project=`, newest first. `through` names the AI app
 * that did it for the person, "" when they did it themselves.
 */
export type ActivityEvent = { id: string; actor: string; action: string; target: string; details: string; at: string; through: string }
export type Activity = { events: ActivityEvent[]; more: boolean }

/** `GET` and `PATCH /console/team`. */
export type TeamInfo = { name: string; slug: string }

/** `GET /team` (snake_case, from before the console). */
export type TeamMember = {
  id: string
  email: string
  full_name: string
  role: "owner" | "admin" | "member" | "platform_admin" | string
  is_active: boolean
  last_login_at: string
  created_at: string
  /** A `data:` address, "" for none. */
  photo: string
  /** How many AI apps they have connected. 0 for those who can't disconnect them. */
  ai_apps: number
}
export type TeamInvite = { id: string; email: string; role: string; status: string; created_at: string; expires_at: string }
export type Team = { members: TeamMember[]; invites: TeamInvite[] }
/** `POST /team/invites`. `accept_url` has no origin, and is answered only this once. */
/** `emailed`: the panel mailed the link too. */
export type InviteCreated = { invite: TeamInvite; token: string; accept_url: string; emailed: boolean }
/** `GET /auth/invite?token=`, for somebody who isn't signed in. */
export type InvitePreview = { tenant_name: string; email: string; role: string }

/** What can be given in an invitation. */
export const ROLES = ["admin", "member"] as const
/** What a role can be changed to. */
export const GIVABLE_ROLES = ["owner", ...ROLES] as const
