"use client"

import { useRouter } from "next/navigation"
import { useId, useState, type FormEvent } from "react"
import { toast } from "sonner"

import { Problem } from "@/components/ui/alert"
import { Button } from "@/components/ui/button"
import { ConfirmDialog } from "@/components/ui/confirm-dialog"
import { CopyButton } from "@/components/ui/copy-button"
import { Field } from "@/components/ui/field"
import { Input } from "@/components/ui/input"
import { Select } from "@/components/ui/select"
import { SwitchField } from "@/components/ui/switch"
import type { SsoChange, SsoConfig } from "@/contract/sso"
import { ROLES } from "@/contract/team"
import { api, reasonOf } from "@/lib/api-client"

const ROLE: Record<string, string> = { admin: "Admin", member: "Member" }
type Text = "provider_label" | "issuer" | "client_id" | "client_secret" | "allowed_domains"

/** Lets a team sign in at its own identity provider, such as Google Workspace or Okta. Owners only. */
export function SsoSettings({ config, callback, link }: { config: SsoConfig; callback: string; link: string }) {
  const router = useRouter()
  const id = useId()
  const [open, setOpen] = useState(config.configured)
  const [busy, setBusy] = useState(false)
  const [removing, setRemoving] = useState(false)
  const [problem, setProblem] = useState<string | null>(null)
  const [typed, setTyped] = useState<SsoChange>({
    provider_label: config.provider_label, issuer: config.issuer, client_id: config.client_id, client_secret: "",
    allowed_domains: config.allowed_domains, default_role: config.default_role,
    new_people_reach: config.new_people_reach, enabled: config.enabled,
  })
  // Without a secret the identity provider refuses every sign-in.
  const missing = typed.enabled && !(typed.issuer.trim() && typed.client_id.trim() && (config.has_secret || typed.client_secret))

  async function save(event: FormEvent) {
    event.preventDefault()
    if (busy) return
    if (missing) return setProblem("Fill in the issuer, the client ID and the client secret before you switch it on.")
    setBusy(true)
    setProblem(null)
    try {
      await api("/sso", { method: "PUT", body: typed })
      setTyped((now) => ({ ...now, client_secret: "" }))
      toast("Single sign-on is saved.")
      router.refresh()
    } catch (error) {
      setProblem(reasonOf(error))
    } finally {
      setBusy(false)
    }
  }

  async function remove() {
    setRemoving(false)
    setBusy(true)
    try {
      await api("/sso", { method: "DELETE" })
      setTyped({
        provider_label: "OpenID Connect", issuer: "", client_id: "", client_secret: "", allowed_domains: "",
        default_role: "member", new_people_reach: "chosen", enabled: false,
      })
      setOpen(false)
      toast("Single sign-on is removed.")
      router.refresh()
    } catch (error) {
      toast.error(reasonOf(error))
    } finally {
      setBusy(false)
    }
  }

  const field = (name: Text, label: string, help?: string, more: { type?: string; placeholder?: string } = {}) => (
    <Field label={label} help={help}>
      <Input
        value={typed[name]} autoComplete="off" spellCheck={false}
        {...more}
        onChange={(event) => setTyped({ ...typed, [name]: event.target.value })}
      />
    </Field>
  )

  return (
    <section aria-labelledby={`${id}-title`} className="mt-10 max-w-[720px]">
      <h2 id={`${id}-title`} className="mb-1.5 text-base font-semibold">Single sign-on</h2>
      <p className="mb-5 text-muted-foreground">
        Lets people sign in at your own identity provider, such as Google Workspace, Okta or Microsoft Entra.
        Somebody new joins the team the first time they sign in.
      </p>
      {!open ? (
        <Button onClick={() => setOpen(true)}>Set up single sign-on</Button>
      ) : (
        <form noValidate onSubmit={save} className="grid max-w-[560px] gap-[18px]">
          <Address label="Address to give to your identity provider" value={callback} what="Address" />
          {field("provider_label", "Provider name")}
          {field("issuer", "Issuer", "The address of your identity provider.", { placeholder: "https://accounts.google.com" })}
          {field("client_id", "Client ID")}
          {field("client_secret", "Client secret", config.has_secret ? "One is stored. Leave this empty to keep it." : undefined, { type: "password" })}
          {field("allowed_domains", "Email domains that may join", "Separated by commas. When it is empty, everybody your identity provider signs in can join.", { placeholder: "example.com, example.org" })}
          <Field label="Role of new people">
            <Select value={typed.default_role} onChange={(event) => setTyped({ ...typed, default_role: event.target.value })}>
              {ROLES.map((r) => <option key={r} value={r}>{ROLE[r]}</option>)}
            </Select>
          </Field>
          {typed.default_role === "member" && (
            <Field label="New people can reach" help="An invitation with its own choice counts more. While you limit somebody who has a password, whoever is new starts without projects.">
              <Select
                value={typed.new_people_reach}
                onChange={(event) => setTyped({ ...typed, new_people_reach: event.target.value as SsoChange["new_people_reach"] })}
              >
                <option value="chosen">Nothing, until an owner gives them projects</option>
                <option value="all">Everything in this account</option>
              </Select>
            </Field>
          )}
          <SwitchField label="People can sign in this way" checked={typed.enabled} onCheckedChange={(enabled) => setTyped({ ...typed, enabled })} />
          {config.enabled && <Address label="Sign-in link for your team" value={link} what="Sign-in link" />}
          <Problem>{problem}</Problem>
          <div className="flex flex-wrap gap-2">
            <Button type="submit" variant="primary" disabled={busy}>Save single sign-on</Button>
            {config.configured && <Button variant="danger" disabled={busy} onClick={() => setRemoving(true)}>Remove</Button>}
          </div>
        </form>
      )}
      <ConfirmDialog
        open={removing}
        title="Remove single sign-on?"
        text="People who only sign in this way can't sign in any more. They stay in the team, and people with a password can still use it."
        confirm="Remove"
        danger
        onConfirm={remove}
        onClose={() => setRemoving(false)}
      />
    </section>
  )
}

function Address({ label, value, what }: { label: string; value: string; what: string }) {
  return (
    <div className="grid gap-1.5">
      <p className="font-medium">{label}</p>
      <div className="flex items-center gap-2 rounded-lg border border-border px-3 py-2">
        <code className="min-w-0 flex-1 font-mono text-[12px] wrap-anywhere">{value}</code>
        <CopyButton text={value} what={what} />
      </div>
    </div>
  )
}
