import type { ApiKey, Webhook } from "@/contract/account"
import type { Role } from "@/contract/plugins"

import { ok, refuse, type Answer } from "./answer"

/** The sample's signed-in person. Its password is `sample-password`. */
export type SampleAccount = {
  /** Which member of the team it is. */
  member: string
  role: Role
  name: string
  email: string
  photo: string
  lastSignIn: string
  password: string
  twoFactor: "off" | "setting-up" | "on"
  backupCodes: number
  keys: ApiKey[]
  webhooks: Webhook[]
}

const DAY = 24 * 60 * 60 * 1000
/** What an authenticator app shows for the sample's secret. */
export const SAMPLE_CODE = "123456"

export function sampleAccount(now: Date): SampleAccount {
  const ago = (days: number) => new Date(now.getTime() - days * DAY).toISOString()
  return {
    member: "m-sam",
    role: "platform_admin",
    name: "Sam Reed",
    email: "sam@northlight.example",
    photo: "",
    lastSignIn: ago(0.01),
    password: "sample-password",
    twoFactor: "off",
    backupCodes: 0,
    keys: [
      { id: "k-deploy", name: "Deploys from CI", scope: "full", prefix: "tth_4f2a", created_at: ago(40), last_used_at: ago(1), expires_at: "" },
      { id: "k-read", name: "Status board", scope: "read", prefix: "tth_91c0", created_at: ago(12), last_used_at: "", expires_at: ago(-78) },
    ],
    webhooks: [
      { id: "w-chat", name: "Team chat", url: "https://hooks.example.com/northlight", events: "deploy.failed,app.down,app.up", enabled: true, created_at: ago(20), last_delivered_at: ago(2), last_status: "200" },
    ],
  }
}

/** `/auth/me` and `/account*`, as the real backend answers them. */
export function account(
  a: SampleAccount, method: string, parts: string[], data: Record<string, never>, counter: () => number,
): Answer | null {
  const path = `${method} ${parts.join("/")}`
  const me = () => ({ id: "p-sam", email: a.email, full_name: a.name, role: a.role, photo: a.photo, last_login_at: a.lastSignIn })
  if (path === "GET auth/me") return ok(me())
  if (path === "PATCH account") {
    const name = String(data.full_name ?? "").trim()
    const email = String(data.email ?? "").trim().toLowerCase()
    if (!name) return refuse(400, "Name cannot be empty.")
    if (!/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(email)) return refuse(400, "A valid email address is required.")
    if (email !== a.email) {
      if (!data.current_password) return refuse(400, "Enter your current password to change your email.")
      if (data.current_password !== a.password) return refuse(400, "Current password is incorrect.")
    }
    Object.assign(a, { name, email })
    return ok(me())
  }
  if (path === "PUT account/photo") {
    const photo = String(data.photo ?? "")
    if (photo.length > 40_000) return refuse(422, "That picture is too large. Use one of at most 29 KB.")
    if (photo && !/^data:image\/(png|jpeg|webp);base64,[A-Za-z0-9+/]+={0,2}$/.test(photo)) return refuse(422, "Use a PNG, JPEG or WebP picture.")
    a.photo = photo
    return ok(me())
  }
  if (path === "POST account/password") {
    if (data.current_password !== a.password) return refuse(400, "Current password is incorrect.")
    const next = String(data.new_password ?? "")
    if (next.length < 10) return refuse(400, "Password must be at least 10 characters long.")
    if (next === a.password) return refuse(400, "New password must differ from the current one.")
    a.password = next
    return ok({ ok: true, token: "" })
  }
  if (path === "GET account/2fa") return ok({ enabled: a.twoFactor === "on", backup_codes_remaining: a.backupCodes })
  if (path === "POST account/2fa/setup") {
    if (a.twoFactor === "on") return refuse(409, "Two-factor authentication is already enabled.")
    a.twoFactor = "setting-up"
    const secret = "JBSWY3DPEHPK3PXP"
    return ok({ secret, otpauth_uri: `otpauth://totp/Tetra:${encodeURIComponent(a.email)}?secret=${secret}&issuer=Tetra` })
  }
  if (path === "POST account/2fa/enable") {
    if (a.twoFactor === "on") return refuse(400, "Two-factor authentication is already enabled.")
    if (a.twoFactor !== "setting-up") return refuse(400, "Start setup before enabling two-factor authentication.")
    if (String(data.code ?? "").replaceAll(" ", "") !== SAMPLE_CODE) {
      return refuse(400, "That code is incorrect. Check your authenticator app and try again.")
    }
    a.twoFactor = "on"
    a.backupCodes = 10
    return ok({ backup_codes: Array.from({ length: 10 }, (_, i) => `sample-${String(i + 1).padStart(2, "0")}`) })
  }
  if (path === "POST account/2fa/disable") {
    if (data.password !== a.password) return refuse(400, "Password is incorrect.")
    Object.assign(a, { twoFactor: "off", backupCodes: 0 })
    return { status: 204, body: null }
  }
  if (path === "GET account/tokens") return ok(a.keys)
  if (path === "POST account/tokens") {
    const n = counter()
    const days = Number(data.expires_in_days ?? 0)
    const key: ApiKey = {
      id: `k-${n}`, name: String(data.name ?? "").trim() || "API key", scope: data.read_only ? "read" : "full",
      prefix: `tth_${String(n).padStart(4, "0")}`, created_at: new Date().toISOString(), last_used_at: "",
      expires_at: days > 0 ? new Date(Date.now() + days * DAY).toISOString() : "",
    }
    a.keys = [key, ...a.keys]
    return { status: 201, body: { ...key, token: `${key.prefix}_sample-secret` } }
  }
  if (method === "DELETE" && parts[0] === "account" && parts[1] === "tokens" && parts.length === 3) {
    if (!a.keys.some((k) => k.id === parts[2])) return refuse(404, "Token not found.")
    a.keys = a.keys.filter((k) => k.id !== parts[2])
    return ok({ ok: true })
  }
  if (path === "GET account/notifications") return ok(a.webhooks)
  if (path === "POST account/notifications") {
    const url = String(data.url ?? "").trim()
    if (!/^https?:\/\//.test(url)) return refuse(400, "URL must start with http:// or https://.")
    const hook: Webhook = {
      id: `w-${counter()}`, name: String(data.name ?? "").trim() || url, url, events: String(data.events ?? "*"),
      enabled: true, created_at: new Date().toISOString(), last_delivered_at: "", last_status: "",
    }
    a.webhooks = [...a.webhooks, hook]
    return { status: 201, body: { ...hook, secret: "whsec_sample" } }
  }
  if (parts[0] === "account" && parts[1] === "notifications" && parts.length >= 3) {
    const hook = a.webhooks.find((w) => w.id === parts[2])
    if (!hook) return refuse(404, "Channel not found.")
    if (method === "DELETE" && parts.length === 3) {
      a.webhooks = a.webhooks.filter((w) => w !== hook)
      return ok({ ok: true })
    }
    if (method === "POST" && parts[3] === "test") {
      Object.assign(hook, { last_delivered_at: new Date().toISOString(), last_status: "200" })
      return ok({ ok: true, status: "200" })
    }
  }
  return null
}
