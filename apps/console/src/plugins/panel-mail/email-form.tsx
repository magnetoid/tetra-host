"use client"

import { useRouter } from "next/navigation"
import { useState, type FormEvent } from "react"
import { toast } from "sonner"

import { Problem } from "@/components/ui/alert"
import { Button } from "@/components/ui/button"
import { Field } from "@/components/ui/field"
import { Input } from "@/components/ui/input"
import { Select } from "@/components/ui/select"
import { SwitchField } from "@/components/ui/switch"
import type { MailSecurity, MailSetup, MailSetupInput, MailTest } from "@/contract/panel-mail"
import { api, reasonOf } from "@/lib/api-client"

/** The port that mail servers use for each kind of security. */
const USUAL_PORT: Record<MailSecurity, number> = { starttls: 587, tls: 465, none: 25 }

const EDITABLE = ["host", "port", "security", "username", "from_address", "from_name", "reply_to", "enabled"] as const

/** `own`: the address of the person here, where a test message goes. */
export function EmailForm({ setup, own }: { setup: MailSetup; own: string }) {
  const router = useRouter()
  const [typed, setTyped] = useState<MailSetupInput>({
    host: setup.host, port: setup.port, security: setup.security, username: setup.username, password: "",
    from_address: setup.from_address, from_name: setup.from_name, reply_to: setup.reply_to, enabled: setup.enabled,
  })
  const [busy, setBusy] = useState<"save" | "test" | null>(null)
  const [problem, setProblem] = useState<string | null>(null)
  const set = <K extends keyof MailSetupInput>(name: K, value: MailSetupInput[K]) => setTyped((now) => ({ ...now, [name]: value }))
  const unreadable = setup.has_password && !setup.password_readable
  // A test uses what is saved, so it waits until what is on the screen is saved too.
  const unsaved = typed.password !== "" || EDITABLE.some((name) => typed[name] !== setup[name])

  function secure(security: MailSecurity) {
    // The port follows, unless somebody chose their own.
    setTyped((now) => ({ ...now, security, port: now.port === USUAL_PORT[now.security] ? USUAL_PORT[security] : now.port }))
  }

  async function save(event: FormEvent) {
    event.preventDefault()
    if (busy) return
    setBusy("save")
    setProblem(null)
    try {
      await api<MailSetup>("/admin/mail", { method: "PUT", body: typed })
      // Kept on the server now. Nothing here needs it any more.
      set("password", "")
      toast("Saved")
      router.refresh()
    } catch (error) {
      setProblem(reasonOf(error))
    }
    setBusy(null)
  }

  async function test() {
    if (busy) return
    setBusy("test")
    setProblem(null)
    try {
      const result = await api<MailTest>("/admin/mail/test", { method: "POST" })
      if (result.sent) toast(`Sent to ${own}`)
      else setProblem(`The test message wasn't sent: ${result.answer}`)
    } catch (error) {
      setProblem(reasonOf(error))
    }
    setBusy(null)
  }

  return (
    <form noValidate onSubmit={save} className="grid max-w-[640px] gap-[18px]">
      <div className="grid gap-[18px] wide:grid-cols-[1fr_110px_150px]">
        <Field label="Server">
          <Input value={typed.host} onChange={(e) => set("host", e.target.value)} placeholder="smtp.example.com" autoComplete="off" spellCheck={false} />
        </Field>
        <Field label="Port">
          <Input type="number" min={1} max={65535} value={typed.port} onChange={(e) => set("port", Number(e.target.value))} />
        </Field>
        <Field label="Security">
                    <Select value={typed.security} onChange={(e) => secure(e.target.value as MailSecurity)}>
            <option value="starttls">STARTTLS</option>
            <option value="tls">TLS</option>
            <option value="none">None</option>
          </Select>
        </Field>
      </div>
      {typed.security === "none" && (
        <p className="-mt-2 text-[13px] text-muted-foreground">Without encryption the panel sends only to a server on this machine, such as localhost.</p>
      )}
      <div className="grid gap-[18px] wide:grid-cols-2">
        <Field label="User name">
          <Input value={typed.username} onChange={(e) => set("username", e.target.value)} autoComplete="off" spellCheck={false} />
        </Field>
        <Field label="Password" help={setup.has_password && !unreadable ? "A password is kept. Type a new one to change it." : undefined}>
          <Input type="password" value={typed.password} onChange={(e) => set("password", e.target.value)} autoComplete="new-password" />
        </Field>
      </div>
      <Problem className="-mt-2">{unreadable && "The password can't be read any more. Type it again."}</Problem>
      <div className="grid gap-[18px] wide:grid-cols-2">
        <Field label="From address">
          <Input type="email" value={typed.from_address} onChange={(e) => set("from_address", e.target.value)} placeholder="no-reply@example.com" autoComplete="off" />
        </Field>
        <Field label="From name">
          <Input value={typed.from_name} onChange={(e) => set("from_name", e.target.value)} autoComplete="off" />
        </Field>
      </div>
      <Field label="Reply-to" help="Where answers go. Leave it empty and they go to the From address.">
        <Input type="email" value={typed.reply_to} onChange={(e) => set("reply_to", e.target.value)} autoComplete="off" />
      </Field>
      <SwitchField label="Send email" checked={typed.enabled} onCheckedChange={(on) => set("enabled", on)} />
      {!setup.console_url && (
        <p className="text-muted-foreground">Set CONSOLE_URL on the server. Without it, messages with a link aren't sent.</p>
      )}
      <Problem>{problem}</Problem>
      <div className="flex flex-wrap items-center gap-3">
        <Button type="submit" variant="primary" disabled={busy !== null}>Save</Button>
        <Button type="button" disabled={busy !== null || unsaved} onClick={test}>Send a test message</Button>
        <span className="text-[13px] text-muted-foreground">{unsaved ? "Save first, then test." : `The test goes to ${own}.`}</span>
      </div>
    </form>
  )
}
