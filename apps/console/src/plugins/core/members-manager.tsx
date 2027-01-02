"use client"

import { useRouter } from "next/navigation"
import { useState, type FormEvent } from "react"
import { toast } from "sonner"

import { RoleChoice } from "@/components/settings/role-choice"
import { Avatar } from "@/components/ui/avatar"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { ConfirmDialog } from "@/components/ui/confirm-dialog"
import { Field } from "@/components/ui/field"
import { Input } from "@/components/ui/input"
import { Select } from "@/components/ui/select"
import { ShownOnce } from "@/components/ui/shown-once"
import { Cell, Row, Table } from "@/components/ui/table"
import { ROLES, type InviteCreated, type Team, type TeamMember } from "@/contract/team"
import { api, reasonOf } from "@/lib/api-client"
import { formatDay } from "@/lib/format"
import { roleOf } from "@/lib/role-words"

import { ChangeReach, choiceOf, ReachFields, reachWords, toSend } from "./reach-form"

const aiApps = (count: number) => `${count} AI ${count === 1 ? "app" : "apps"}`

/** `account` is the name of the account whose people these are. */
export function MembersManager({ team, me, canManage, account }: { team: Team; me: string; canManage: boolean; account: string }) {
  const router = useRouter()
  const [busy, setBusy] = useState(false)
  const [removing, setRemoving] = useState<TeamMember | null>(null)
  const [giving, setGiving] = useState<TeamMember | null>(null)
  const [cutting, setCutting] = useState<TeamMember | null>(null)
  const [email, setEmail] = useState("")
  const [role, setRole] = useState<string>("member")
  const [reach, setReach] = useState(choiceOf(null))
  const [link, setLink] = useState<{ email: string; url: string; emailed: boolean } | null>(null)
  const members = team.members.filter((m) => m.is_active)
  const oneOwner = members.filter((m) => m.role === "owner").length === 1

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
      const made = await api<InviteCreated>("/team/invites", { method: "POST", body: {
        email: email.trim(), role, ...(role === "member" && { reach: toSend(reach, team.projects) }),
      } })
      setLink({ email: made.invite.email, url: `${window.location.origin}${made.accept_url}`, emailed: made.emailed })
      setEmail("")
      setReach(choiceOf(null))
    } catch (error) {
      toast.error(reasonOf(error))
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="grid grid-cols-[minmax(0,1fr)] gap-8">
      <Table label="People in the team" columns={canManage ? ["Person", "Role", "Can reach", "What you can do"] : ["Person", "Role"]}>
        {members.map((m) => {
          const name = m.full_name || m.email
          const fixed = !canManage || m.email === me || m.role === "platform_admin" || (m.role === "owner" && oneOwner)
          return (
            <Row key={m.id}>
              <Cell className="basis-full">
                <div className="flex items-center gap-3">
                  <Avatar name={name} photo={m.photo} />
                  <div className="min-w-0">
                    <p className="font-medium">{name}{m.email === me && " (you)"}</p>
                    <p className="text-[13px] text-muted-foreground">{m.email}</p>
                    {m.ai_apps > 0 && (
                      <p className="text-[13px] text-muted-foreground">
                        {aiApps(m.ai_apps)}{" "}
                        <Button variant="link" aria-label={`Disconnect the AI apps of ${name}`} disabled={busy} onClick={() => setCutting(m)}>
                          Disconnect
                        </Button>
                      </p>
                    )}
                  </div>
                </div>
              </Cell>
              <Cell>
                {fixed ? <Badge>{roleOf(m.role)}</Badge> : (
                  <RoleChoice name={name} role={m.role} account={account} disabled={busy}
                    onChoose={(next) =>
                      send(`/team/members/${m.id}/role`, { method: "POST", body: { role: next } }, `${name} is now ${roleOf(next).toLowerCase()}.`)
                    } />
                )}
              </Cell>
              {canManage && (
                <Cell className="text-[13px]">
                  {m.reach ? reachWords(m.reach) : "Everything"}{" "}
                  {m.role === "member" && (
                    <Button variant="link" aria-label={`Change what ${name} can reach`} disabled={busy} onClick={() => setGiving(m)}>
                      Change
                    </Button>
                  )}
                </Cell>
              )}
              {canManage && (
                <Cell>
                  {!fixed && (
                    <Button variant="link" aria-label={`Remove ${name}`} disabled={busy} onClick={() => setRemoving(m)}>
                      Remove
                    </Button>
                  )}
                </Cell>
              )}
            </Row>
          )
        })}
      </Table>

      {team.invites.length > 0 && (
        <section aria-labelledby="invited">
          <h3 id="invited" className="mb-2 font-semibold">Invited</h3>
          <ul className="divide-y divide-border border-y border-border">
            {team.invites.map((i) => (
              <li key={i.id} className="flex flex-wrap items-center gap-x-4 gap-y-1 py-2.5">
                <span className="min-w-0 flex-1 basis-48">
                  <span className="block truncate">{i.email}</span>
                  {i.reach && !i.reach.everything && <span className="block text-[13px] wrap-anywhere text-muted-foreground">{reachWords(i.reach)}</span>}
                </span>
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
            <Field label="Email" className="min-w-[220px] flex-1">
              <Input type="email" value={email} onChange={(event) => setEmail(event.target.value)} placeholder="name@example.com" />
            </Field>
            <Field label="Role">
              <Select value={role} onChange={(event) => setRole(event.target.value)}>
                {ROLES.map((r) => <option key={r} value={r}>{roleOf(r)}</option>)}
              </Select>
            </Field>
            <Button type="submit" variant="primary" disabled={busy || !email.trim()}>Make an invitation link</Button>
          </div>
          {role === "member" && <ReachFields legend="Can reach" choice={reach} onChange={setReach} projects={team.projects} />}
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
      <ConfirmDialog
        open={cutting !== null}
        title={`Disconnect ${aiApps(cutting?.ai_apps ?? 0)} of ${cutting?.full_name || cutting?.email}?`}
        text="They stop working at once. The person stays in the team and can connect them again."
        confirm="Disconnect"
        danger
        onConfirm={() => {
          const m = cutting
          setCutting(null)
          if (m) send(`/team/members/${m.id}/ai-apps`, { method: "DELETE" }, `The AI apps of ${m.full_name || m.email} are disconnected.`)
        }}
        onClose={() => setCutting(null)}
      />
      {giving && (
        <ChangeReach
          member={giving} projects={team.projects} onClose={() => setGiving(null)}
          onSaved={() => (toast(`What ${giving.full_name || giving.email} can reach is saved.`), router.refresh())}
        />
      )}
      {link && (
        <ShownOnce
          title={link.emailed ? `An invitation is on its way to ${link.email}` : `Send this link to ${link.email}`}
          text={`${link.emailed ? "You can also send this link yourself. " : ""}It works once, for 14 days, and isn't shown again. If it's lost, cancel the invitation and make a new one.`}
          value={link.url}
          what="Invitation link"
          onDone={() => (setLink(null), router.refresh())}
        />
      )}
    </div>
  )
}
