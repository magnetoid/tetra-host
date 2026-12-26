"use client"

import { useRouter } from "next/navigation"
import { useState } from "react"
import { toast } from "sonner"

import { RoleChoice } from "@/components/settings/role-choice"
import { Badge } from "@/components/ui/badge"
import { Cell, Row, Table } from "@/components/ui/table"
import type { AccountDetail } from "@/contract/accounts"
import { api, reasonOf } from "@/lib/api-client"
import { formatDay } from "@/lib/format"
import { roleOf } from "@/lib/role-words"

const SMALL = "text-[13px] text-muted-foreground"

/** Who is in the account. A platform admin changes roles here, for when its owner can't. */
export function AccountPeople({ account }: { account: Pick<AccountDetail, "slug" | "name" | "is_platform" | "team"> }) {
  const router = useRouter()
  const [busy, setBusy] = useState(false)
  const oneOwner = account.team.filter((p) => p.role === "owner").length === 1

  async function change(id: string, name: string, role: string) {
    setBusy(true)
    try {
      await api(`/admin/accounts/${encodeURIComponent(account.slug)}/people/${encodeURIComponent(id)}/role`, { method: "POST", body: { role } })
      toast(`${name} is now ${roleOf(role).toLowerCase()}.`)
      router.refresh()
    } catch (error) {
      toast.error(reasonOf(error))
    } finally {
      setBusy(false)
    }
  }

  return (
    <Table label="People" columns={["Person", "Role", "Second step", "Last sign-in"]}>
      {account.team.map((p) => {
        const name = p.name || p.email
        const lastOwner = p.role === "owner" && oneOwner
        return (
          <Row key={p.id}>
            <Cell className="basis-full">
              <p className="font-medium">{name}</p>
              <p className={SMALL}>{p.email}</p>
            </Cell>
            <Cell>
              {lastOwner || p.role === "platform_admin" ? <Badge>{roleOf(p.role)}</Badge> : (
                <RoleChoice name={name} role={p.role} account={account.name} disabled={busy} noOwner={account.is_platform}
                  onChoose={(role) => change(p.id, name, role)} />
              )}
              {lastOwner && account.team.length > 1 && <p className={`mt-1 ${SMALL}`}>The only owner. Make somebody else an owner first.</p>}
            </Cell>
            <Cell><Badge tone={p.second_step ? "ok" : "off"}>{p.second_step ? "Second step on" : "Second step off"}</Badge></Cell>
            <Cell className={SMALL}>{p.last_sign_in ? <><span className="@2xl:hidden">Last sign-in </span>{formatDay(p.last_sign_in)}</> : "Never"}</Cell>
          </Row>
        )
      })}
    </Table>
  )
}
