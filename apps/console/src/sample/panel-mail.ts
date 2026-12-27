import type { MailMessage, MailSetup, MailSetupInput, MailTest, SignInWays } from "@/contract/panel-mail"

import { ok, refuse, type Answer } from "./answer"
import type { Store } from "./store"

export type SamplePanelMail = { setup: MailSetup; messages: MailMessage[]; resetUsed: boolean }

const MINUTE = 60 * 1000
const GONE = "This link doesn't work any more. Ask for a new one."
const NOT_FILLED_IN = "Fill in the server and the From address first."

export function samplePanelMail(now: Date): SamplePanelMail {
  const message = (id: string, to_address: string, kind: string, status: MailMessage["status"], ago: number, tries = 1, last_error = ""): MailMessage => ({
    id, to_address, kind, status, tries, last_error, created_at: new Date(now.getTime() - ago * MINUTE).toISOString(),
  })
  return {
    setup: {
      host: "smtp.northlight.example", port: 587, security: "starttls", username: "no-reply@northlight.example",
      has_password: true, password_readable: true, from_address: "no-reply@northlight.example", from_name: "Northlight Hosting",
      reply_to: "", enabled: true, console_url: "https://console.northlight.example", ready: true,
    },
    messages: [
      message("pm-4", "kim@northlight.example", "invite", "sent", 12),
      message("pm-3", "ada@northlight.example", "notice.password", "queued", 40, 1, "451 4.7.1 Try again later"),
      message("pm-2", "lee@nortlight.example", "invite", "failed", 26 * 60, 5, "550 5.1.1 No such user here"),
      message("pm-1", "ana@harborcafe.example", "reset", "sent", 3 * 24 * 60),
    ],
    resetUsed: false,
  }
}

/** Whether the sample panel would mail a link now. */
export const mailReady = (store: Store) => store.panelMail.setup.ready

/** Platform admins' Email section, and what the sign-in pages ask before anybody is signed in. */
export function panelMail(store: Store, method: string, parts: string[], data: Record<string, unknown>, now: Date): Answer | null {
  const mail = store.panelMail
  const path = `${method} ${parts.join("/")}`
  if (path === "GET auth/ways") return ok({ forgot: mail.setup.ready } satisfies SignInWays)
  if (path === "POST auth/forgot") {
    const email = String(data.email ?? "").trim().toLowerCase()
    if (mail.setup.ready && email === store.account.email) {
      mail.messages.unshift({ id: `pm-${mail.messages.length + 1}`, to_address: email, kind: "reset", status: "sent", tries: 1, last_error: "", created_at: now.toISOString() })
    }
    // The same for every address.
    return ok({ ok: true })
  }
  if (path === "POST auth/reset") {
    if (data.token !== "sample-reset" || mail.resetUsed) return refuse(400, GONE)
    if (String(data.password ?? "").length < 10) return refuse(400, "Password must be at least 10 characters long.")
    mail.resetUsed = true
    return ok({ ok: true })
  }
  if (parts[0] !== "admin" || parts[1] !== "mail") return null
  if (path === "GET admin/mail") return ok(mail.setup)
  if (path === "PUT admin/mail") {
    const given = data as Partial<MailSetupInput>
    const text = (name: "host" | "username" | "from_address" | "from_name" | "reply_to") => String(given[name] ?? "").trim()
    const [host, from_address, reply_to] = [text("host"), text("from_address"), text("reply_to")]
    const port = Number(given.port)
    const security = given.security ?? "starttls"
    if (!["starttls", "tls", "none"].includes(security)) return refuse(400, "Security is starttls, tls or none.")
    if (!Number.isInteger(port) || port < 1 || port > 65535) return refuse(400, "The port is a number from 1 to 65535.")
    if (from_address && !from_address.includes("@")) return refuse(400, "The From address isn't an email address.")
    if (reply_to && !reply_to.includes("@")) return refuse(400, "The Reply-to address isn't an email address.")
    if (security === "none" && host && !["localhost", "127.0.0.1", "::1"].includes(host)) {
      return refuse(400, "Without encryption the panel sends only to a server on this machine.")
    }
    if (given.enabled && !(host && from_address)) return refuse(400, NOT_FILLED_IN)
    const typed = Boolean(given.password)
    if (mail.setup.has_password && !typed && host !== mail.setup.host) return refuse(400, "Type the password again for another server.")
    const has_password = mail.setup.has_password || typed
    const password_readable = typed || mail.setup.password_readable
    const enabled = Boolean(given.enabled)
    mail.setup = {
      ...mail.setup, host, port, security, username: text("username"), from_address, from_name: text("from_name"), reply_to,
      enabled, has_password, password_readable,
      ready: enabled && Boolean(host && from_address && mail.setup.console_url) && password_readable,
    }
    return ok(mail.setup)
  }
  if (path === "POST admin/mail/test") {
    const { host, from_address, has_password, password_readable } = mail.setup
    if (!(host && from_address)) return ok({ sent: false, answer: NOT_FILLED_IN } satisfies MailTest)
    if (has_password && !password_readable) {
      return ok({ sent: false, answer: "The password can't be read any more. Type it again." } satisfies MailTest)
    }
    return ok({ sent: true, answer: "Sent" } satisfies MailTest)
  }
  if (path === "GET admin/mail/messages") return ok({ messages: mail.messages.slice(0, 50) })
  return null
}
