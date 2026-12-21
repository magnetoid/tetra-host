"use client"

import * as Dialog from "@radix-ui/react-dialog"
import { useRouter } from "next/navigation"
import { useState, type FormEvent } from "react"
import { toast } from "sonner"

import { Button } from "@/components/ui/button"
import { ConfirmDialog } from "@/components/ui/confirm-dialog"
import { CopyButton } from "@/components/ui/copy-button"
import { Input } from "@/components/ui/input"
import { Select } from "@/components/ui/select"
import { ROLES, type InviteCreated, type Team, type TeamMember } from "@/contract/team"
import { api, reasonOf } from "@/lib/api-client"
import { formatDay } from "@/lib/format"

const ROLE: Record<string, string> = { owner: "Owner", admin: "Admin", member: "Member", platform_admin: "Platform staff" }
const roleOf = (role: string) => ROLE[role] ?? role

export function MembersManager({ team, me, canManage }: { team: Team; me: string; canManage: boolean }) {
  const router = useRouter()
  const [busy, setBusy] = useState(false)
  const [removing, setRemoving] = useState<TeamMember | null>(null)
  const [email, setEmail] = useState("")
  const [role, setRole] = useState<string>("member")
  const [link, setLink] = useState<{ email: string; url: string } | null>(null)
  const members = team.members.filter((m) => m.is_active)

  async function send(path: string, init: { method: "POST" | "DELETE"; body?: unknown }, done: string) {
    setBusy(true)
    try {
      await api(path, init)
      toast(done)
      router.refresh()
    } catch (error) {
      toast.error(reasonOf(error))
    } finally {
      setBusy(false)
    }
  }

  async function invite(event: FormEvent) {
    event.preventDefault()
    if (!email.trim() || busy) return
    setBusy(true)
    try {
      const made = await api<InviteCreated>("/team/invites", { method: "POST", body: { email: email.trim(), role } })
      setLink({ email: made.invite.email, url: `${window.location.origin}${made.accept_url}` })
      setEmail("")
    } catch (error) {
      toast.error(reasonOf(error))
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="grid max-w-[720px] gap-8">
      <ul aria-label="People in the team" className="divide-y divide-border border-y border-border">
        {members.map((m) => {
          const fixed = !canManage || m.email === me || m.role === "platform_admin" || m.role === "owner"
          return (
            <li key={m.id} className="flex flex-wrap items-center gap-x-4 gap-y-2 py-3">
              <div className="min-w-0 flex-1">
                <p className="truncate font-medium">{m.full_name || m.email}{m.email === me && " (you)"}</p>
                <p className="truncate text-[13px] text-muted-foreground">{m.email}</p>
              </div>
              {fixed ? (
                <span className="text-muted-foreground">{roleOf(m.role)}</span>
              ) : (
                <>
                  <Select
                    aria-label={`Role of ${m.full_name || m.email}`}
                    value={m.role}
                    disabled={busy}
                    onChange={(event) =>
                      send(`/team/members/${m.id}/role`, { method: "POST", body: { role: event.target.value } }, `${m.full_name || m.email} is now ${roleOf(event.target.value).toLowerCase()}.`)
                    }
                  >
                    {ROLES.map((r) => <option key={r} value={r}>{roleOf(r)}</option>)}
                  </Select>
                  <Button variant="link" aria-label={`Remove ${m.full_name || m.email}`} disabled={busy} onClick={() => setRemoving(m)}>
                    Remove
                  </Button>
                </>
              )}
            </li>
          )
        })}
      </ul>

      {team.invites.length > 0 && (
        <section aria-labelledby="invited">
          <h3 id="invited" className="mb-2 font-semibold">Invited</h3>
          <ul className="divide-y divide-border border-y border-border">
            {team.invites.map((i) => (
              <li key={i.id} className="flex flex-wrap items-center gap-x-4 gap-y-1 py-2.5">
                <span className="min-w-0 flex-1 truncate">{i.email}</span>
                <span className="text-[13px] text-muted-foreground">{`${roleOf(i.role)}, until ${formatDay(i.expires_at)}`}</span>
                {canManage && (
                  <Button variant="link" aria-label={`Cancel the invitation of ${i.email}`} disabled={busy}
                    onClick={() => send(`/team/invites/${i.id}`, { method: "DELETE" }, `The invitation of ${i.email} is cancelled.`)}>
                    Cancel
                  </Button>
                )}
              </li>
            ))}
          </ul>
        </section>
      )}

      {canManage ? (
        <form onSubmit={invite} aria-labelledby="invite" className="grid gap-3">
          <h3 id="invite" className="font-semibold">Invite someone</h3>
          <div className="flex flex-wrap items-end gap-2.5">
            <label className="grid min-w-[220px] flex-1 gap-1.5">
              Email
              <Input type="email" value={email} onChange={(event) => setEmail(event.target.value)} placeholder="name@example.com" />
            </label>
            <label className="grid gap-1.5">
              Role
              <Select value={role} onChange={(event) => setRole(event.target.value)}>
                {ROLES.map((r) => <option key={r} value={r}>{roleOf(r)}</option>)}
              </Select>
            </label>
            <Button type="submit" variant="primary" disabled={busy || !email.trim()}>Make an invitation link</Button>
          </div>
        </form>
      ) : (
        <p className="text-[13px] text-muted-foreground">Only team owners invite people and change roles.</p>
      )}

      <ConfirmDialog
        open={removing !== null}
        title={`Remove ${removing?.full_name || removing?.email}?`}
        text="They can't sign in any more. What they made stays, and so does what they did in Activity."
        confirm="Remove"
        danger
        onConfirm={() => {
          const m = removing
          setRemoving(null)
          if (m) send(`/team/members/${m.id}`, { method: "DELETE" }, `${m.full_name || m.email} is removed.`)
        }}
        onClose={() => setRemoving(null)}
      />
      {link && (
        <Dialog.Root open onOpenChange={(next) => !next && (setLink(null), router.refresh())}>
          <Dialog.Portal>
            <Dialog.Overlay className="fixed inset-0 z-40 bg-scrim" />
            <Dialog.Content
              role="alertdialog"
              className="fixed top-1/2 left-1/2 z-50 w-[calc(100vw-32px)] max-w-[480px] -translate-x-1/2 -translate-y-1/2 rounded-3xl border border-border bg-popover p-5 text-popover-foreground shadow-lg outline-none"
            >
              <Dialog.Title className="text-base font-semibold wrap-anywhere">{`Send this link to ${link.email}`}</Dialog.Title>
              <Dialog.Description className="mt-1.5 text-muted-foreground">
                {"It works once, for 14 days, and isn't shown again. If it's lost, cancel the invitation and make a new one."}
              </Dialog.Description>
              <div className="mt-4 flex items-center gap-2 rounded-lg border border-border px-3 py-2">
                <code className="min-w-0 flex-1 font-mono text-[12px] wrap-anywhere">{link.url}</code>
                <CopyButton text={link.url} what="Invitation link" />
              </div>
              <div className="mt-5 flex justify-end">
                <Button variant="primary" onClick={() => (setLink(null), router.refresh())}>Done</Button>
              </div>
            </Dialog.Content>
          </Dialog.Portal>
        </Dialog.Root>
      )}
    </div>
  )
}
