/** The signed-in person's own account, from before the console (snake_case). */

/**
 * `GET /auth/me`, and the answer of `PATCH /account {full_name, email, current_password}`, where only another
 * email needs the password, and of `PUT /account/photo {photo}`. `photo` is a `data:` address of at most 40,000
 * characters, "" for none. `last_login_at` is "" before the first time.
 */
export type Me = { id: string; email: string; full_name: string; role: string; photo: string; last_login_at: string }

/** `GET /account/2fa`. */
export type TwoFactor = { enabled: boolean; backup_codes_remaining: number }
/** `POST /account/2fa/setup`: not on until a code from the app is confirmed. */
export type TwoFactorSetup = { secret: string; otpauth_uri: string }
/** `POST /account/2fa/enable {code}`: shown this once. */
export type BackupCodes = { backup_codes: string[] }

/** `GET /account/tokens`. Times are "" when there are none. */
export type ApiKey = {
  id: string
  name: string
  scope: "full" | "read"
  prefix: string
  created_at: string
  last_used_at: string
  expires_at: string
}
/** `POST /account/tokens {name, read_only, expires_in_days}`: the key is shown this once. */
export type ApiKeyCreated = ApiKey & { token: string }

/** `GET /account/notifications`: the team's webhooks. `events` is "*" or a comma-separated list. */
export type Webhook = {
  id: string
  name: string
  url: string
  events: string
  enabled: boolean
  created_at: string
  last_delivered_at: string
  last_status: string
}
/** `POST /account/notifications {name, url, events}`: the signing secret is shown this once. */
export type WebhookCreated = Webhook & { secret: string }
/** `POST /account/notifications/{id}/test`. */
export type WebhookTest = { ok: boolean; status: string }

export const EVENTS = [
  { key: "deploy.succeeded", label: "A deployment went live" },
  { key: "deploy.failed", label: "A deployment failed" },
  { key: "app.down", label: "A site went down" },
  { key: "app.up", label: "A site came back" },
  { key: "backup.failed", label: "A backup failed" },
  { key: "backup.copy_late", label: "A backup has no copy off the server after a day" },
  { key: "security.attacks", label: "An app is attacked many times in an hour" },
  { key: "security.unwatched", label: "Nobody watches for attacks (platform admins)" },
] as const
