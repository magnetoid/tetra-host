"use client"

import { useState } from "react"

import { ConfirmDialog } from "@/components/ui/confirm-dialog"
import { Select } from "@/components/ui/select"
import { GIVABLE_ROLES } from "@/contract/team"

import { roleOf } from "@/lib/role-words"

/** Somebody's role. Making them an owner asks first, as an owner can do everything. */
export function RoleChoice({ name, role, account, disabled, noOwner = false, onChoose }: {
  name: string
  role: string
  /** The name of the account they are in. */
  account: string
  disabled: boolean
  /** In the panel's own account, which has platform admins instead of owners. */
  noOwner?: boolean
  onChoose: (role: string) => void
}) {
  const [asking, setAsking] = useState(false)
  return (
    <>
      <Select aria-label={`Role of ${name}`} value={role} disabled={disabled}
        onChange={(event) => (event.target.value === "owner" ? setAsking(true) : onChoose(event.target.value))}>
        {GIVABLE_ROLES.filter((r) => r !== "owner" || role === "owner" || !noOwner).map((r) => <option key={r} value={r}>{roleOf(r)}</option>)}
      </Select>
      <ConfirmDialog open={asking} title={`Make ${name} an owner?`} confirm="Make owner"
        text={`${name} can then do everything in ${account}, also remove other owners.`}
        onConfirm={() => { setAsking(false); onChoose("owner") }} onClose={() => setAsking(false)} />
    </>
  )
}
