/**
 * `GET /console/activity`: what happened in the team, or in `?project=`, newest first. `through` names the AI app
 * that did it for the person, "" when they did it themselves.
 */
export type ActivityEvent = { id: string; actor: string; action: string; target: string; details: string; at: string; through: string }
export type Activity = { events: ActivityEvent[]; more: boolean }

/** `GET` and `PATCH /console/team`. */
export type TeamInfo = { name: string; slug: string }

/** `look`: its apps, without changing anything. `mail`: its mailboxes and forwarding. */
export type ProjectReach = { project: string; name: string; look: boolean; mail: boolean }
/** What a member can reach. `looks_after_mail` is of the whole account, and only goes with `everything`. */
export type Reach = { everything: boolean; looks_after_mail: boolean; projects: ProjectReach[] }
/** A project that can be given, and whether it has mail to give. */
/** `mail`: the mail domains that go with it. */
export type ProjectToGive = { project: string; name: string; mail: string[] }
/** `PUT /team/members/{id}/reach`. Apps that a push no longer deploys, as this person had set that up, and those of
 *  which nobody knows who did. The same of notices, which tell of every project. */
export type ReachChanged = {
  member: TeamMember; pushes_off: string[]; pushes_unknown: string[]; notices_off: string[]; notices_unknown: string[]
}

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
  /** Null for those who can't change it. */
  reach: Reach | null
}
export type TeamInvite = {
  id: string; email: string; role: string; status: string; created_at: string; expires_at: string; reach: Reach | null
}
/** `projects` are those a member can be given, empty for those who can't give them. */
export type Team = { members: TeamMember[]; invites: TeamInvite[]; projects: ProjectToGive[] }
/** `POST /team/invites`. `accept_url` has no origin, and is answered only this once. */
/** `emailed`: the panel mailed the link too. */
export type InviteCreated = { invite: TeamInvite; token: string; accept_url: string; emailed: boolean }
/** `GET /auth/invite?token=`, for somebody who isn't signed in. */
export type InvitePreview = { tenant_name: string; email: string; role: string }

/** What can be given in an invitation. */
export const ROLES = ["admin", "member"] as const
/** What a role can be changed to. */
export const GIVABLE_ROLES = ["owner", ...ROLES] as const
