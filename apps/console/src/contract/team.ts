/** `GET /console/activity`: what happened in the team, or in `?project=`, newest first. */
export type ActivityEvent = { id: string; actor: string; action: string; target: string; details: string; at: string }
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
}
export type TeamInvite = { id: string; email: string; role: string; status: string; created_at: string; expires_at: string }
export type Team = { members: TeamMember[]; invites: TeamInvite[] }
/** `POST /team/invites`. `accept_url` has no origin, and is answered only this once. */
export type InviteCreated = { invite: TeamInvite; token: string; accept_url: string }
/** `GET /auth/invite?token=`, for somebody who isn't signed in. */
export type InvitePreview = { tenant_name: string; email: string; role: string }

/** What can be given in an invitation, or changed to. */
export const ROLES = ["admin", "member"] as const
