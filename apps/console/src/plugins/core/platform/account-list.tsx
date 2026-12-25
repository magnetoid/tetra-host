"use client"

import Link from "next/link"
import { useState } from "react"

import { Badge } from "@/components/ui/badge"
import { Input } from "@/components/ui/input"
import { Cell, Row, Table } from "@/components/ui/table"
import type { AccountRow } from "@/contract/accounts"
import type { Plan } from "@/contract/usage"
import { formatDay } from "@/lib/format"

import { ChangePlan } from "./change-plan"
import { TeamActions } from "./team-actions"
import { counted, STATE, STATE_TONE } from "./words"

/** The accounts in the order they came. `plans`: those one can be put on. */
export function AccountList({ accounts, plans }: { accounts: AccountRow[]; plans: Plan[] }) {
  const [query, setQuery] = useState("")
  const wanted = query.trim().toLowerCase()
  const shown = accounts.filter((a) =>
    [a.name, a.slug, ...a.owners.flatMap((o) => [o.name, o.email])].some((text) => text.toLowerCase().includes(wanted)))
  return (
    <>
      <Input type="search" aria-label="Search accounts" placeholder="Search accounts" value={query}
        className="mb-5 w-full max-w-64" onChange={(event) => setQuery(event.target.value)} />
      {shown.length === 0 ? (
        <p className="text-muted-foreground">{`No account fits “${query.trim()}”.`}</p>
      ) : (
        <Table label="Accounts" columns={["Account", "State", "Owner", "Plan and people", "What you can do"]}>
          {shown.map((account) => <OneAccount key={account.slug} account={account} plans={plans} />)}
        </Table>
      )}
    </>
  )
}

const SMALL = "text-[13px] text-muted-foreground"

function OneAccount({ account, plans }: { account: AccountRow; plans: Plan[] }) {
  const { slug, name, status, is_platform, owners } = account
  return (
    <Row>
      <Cell className="flex-1 basis-1/2">
        <Link href={`/admin/accounts/${encodeURIComponent(slug)}`} className="font-medium hover:underline">{name}</Link>
        <p className={SMALL}>{slug}</p>
        {is_platform && <p className={SMALL}>This panel</p>}
      </Cell>
      <Cell><Badge tone={STATE_TONE[status]}>{STATE[status]}</Badge></Cell>
      <Cell className="basis-full">
        {owners.length === 0 && <p className="text-muted-foreground">{is_platform ? "Platform admins" : "No owner yet"}</p>}
        {owners.map((owner) => (
          <div key={owner.email}>
            {owner.name && <p>{owner.name}</p>}
            <p className={`@2xl:max-w-[190px] @2xl:wrap-break-word ${SMALL}`}>{owner.email}</p>
          </div>
        ))}
      </Cell>
      <Cell className={`basis-full ${SMALL}`}>
        <p>{account.plan_key || "No plan"}</p>
        <p className="@2xl:whitespace-nowrap">{`${counted(account.people, "person", "people")}, ${counted(account.projects, "project", "projects")}`}</p>
        <p className="@2xl:whitespace-nowrap">{account.last_sign_in ? `Last sign-in ${formatDay(account.last_sign_in)}` : "Nobody signed in yet"}</p>
      </Cell>
      <Cell>
        {!is_platform && (
          <div className="flex flex-wrap gap-2 @2xl:flex-col @2xl:items-start">
            {plans.length > 0 && status !== "rejected" && <ChangePlan account={account} plans={plans} />}
            <TeamActions account={account} />
          </div>
        )}
      </Cell>
    </Row>
  )
}
