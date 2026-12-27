export type MailSecurity = "starttls" | "tls" | "none"

/** `GET /admin/mail`: how the panel's own email is set up. The password is never part of it. */
export type MailSetup = {
  host: string
  port: number
  security: MailSecurity
  username: string
  has_password: boolean
  /** False after the server's secret changed: the kept password must be typed again. */
  password_readable: boolean
  from_address: string
  from_name: string
  reply_to: string
  enabled: boolean
  /** Where links in messages lead. Empty: messages with a link aren't sent. */
  console_url: string
  ready: boolean
}

/** `PUT /admin/mail`. An empty password keeps the one that is kept. */
export type MailSetupInput = Pick<
  MailSetup, "host" | "port" | "security" | "username" | "from_address" | "from_name" | "reply_to" | "enabled"
> & { password: string }

/** `POST /admin/mail/test`. `answer` is "Sent", or what the mail server said. */
export type MailTest = { sent: boolean; answer: string }

/** One of `GET /admin/mail/messages`. Never the text of a message. */
export type MailMessage = {
  id: string
  created_at: string
  to_address: string
  kind: string
  status: "queued" | "sent" | "failed"
  tries: number
  last_error: string
}
export type MailMessages = { messages: MailMessage[] }

/** `GET /auth/ways`, for somebody who isn't signed in. */
export type SignInWays = { forgot: boolean }
