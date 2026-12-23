"use client"

import { toast } from "sonner"

import { AuthPage } from "@/components/auth/auth-page"
import { Button } from "@/components/ui/button"
import type { Capabilities } from "@/contract/plugins"
import { signOut } from "@/lib/sign-out"

const WORDS: Record<string, { title: string; text: (team: string) => string }> = {
  pending: {
    title: "Your team is waiting for approval",
    text: (team) => `We look at every new team before it can start. Once ${team} is approved, this page opens your projects.`,
  },
  suspended: {
    title: "Your team is suspended",
    text: (team) => `${team} can't be used for now. Contact support to have it opened again.`,
  },
  rejected: {
    title: "Your team wasn't approved",
    text: (team) => `${team} can't be used. Contact support if you think this is a mistake.`,
  },
}

/** Instead of the panel, when the platform doesn't let the team work. The backend refuses every change anyway. */
export function TeamClosed({ team, person }: Pick<Capabilities, "team" | "person">) {
  const { title, text } = WORDS[team.status] ?? WORDS.suspended
  return (
    <AuthPage title={title} waiting={team.status === "pending"}>
      <p className="wrap-anywhere">{text(team.name)}</p>
      <p className="mt-3 mb-6 text-muted-foreground wrap-anywhere">{`Signed in as ${person.email}.`}</p>
      <div className="flex flex-wrap gap-2">
        {team.status === "pending" && <Button variant="primary" onClick={() => window.location.reload()}>Check again</Button>}
        <Button onClick={() => signOut((reason) => toast.error(reason))}>Sign out</Button>
      </div>
    </AuthPage>
  )
}
