"use client"

import { useState, type FormEvent } from "react"

import { Button } from "@/components/ui/button"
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
    <form onSubmit={go} className="grid gap-1.5">
      <label htmlFor="sso-team" className="font-medium">{"Team's short name"}</label>
      <div className="flex gap-2">
        <Input
          id="sso-team" value={team} onChange={(event) => setTeam(event.target.value)} autoFocus
          autoCapitalize="none" autoComplete="organization" spellCheck={false} aria-describedby="sso-team-help" className="flex-1"
        />
        <Button type="submit" disabled={!slug}>Continue</Button>
      </div>
      <p id="sso-team-help" className="text-[13px] text-muted-foreground">
        It is in the sign-in link that your team gave you.
      </p>
    </form>
  )
}
