"use client"

import { useState, type FormEvent } from "react"

import { Button } from "@/components/ui/button"
import { Field } from "@/components/ui/field"
import { Input } from "@/components/ui/input"
import { leaveFor } from "@/lib/leave-for"

/** Signs in at the identity provider of a team, once the person says which team. `next` is where they were going. */
export function SsoForm({ next }: { next?: string }) {
  const [open, setOpen] = useState(false)
  const [team, setTeam] = useState("")
  const slug = team.trim().toLowerCase()

  function go(event: FormEvent) {
    event.preventDefault()
    if (slug) leaveFor(`/auth/sso/${encodeURIComponent(slug)}/login${next ? `?next=${encodeURIComponent(next)}` : ""}`)
  }

  if (!open) return <Button className="w-full" onClick={() => setOpen(true)}>Use single sign-on</Button>
  return (
    <form onSubmit={go} className="grid gap-[18px]">
      <Field label="Team's short name" help="It is in the sign-in link that your team gave you.">
        <Input
          value={team} onChange={(event) => setTeam(event.target.value)} autoFocus
          autoCapitalize="none" autoComplete="organization" spellCheck={false}
        />
      </Field>
      <Button type="submit" disabled={!slug}>Continue</Button>
    </form>
  )
}
