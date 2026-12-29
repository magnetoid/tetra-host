"use client"

import type { ReactNode } from "react"

import { useDeploymentAction } from "@/components/project/use-deployment-action"
import { Button } from "@/components/ui/button"
import type { Variables } from "@/contract/projects"
import { cn } from "@/lib/cn"

const WAIT = "Your changes wait. The app gets them with its next deployment, not with a restart."
const UNKNOWN = "If you changed something, the app gets it with its next deployment, not with a restart."

/** Whether an app has the variables that are saved, and what brings them. Nothing when it has. */
export function ApplyChanges({ project, env, app, variables: { waiting, applies, unreadable, readOnly } }: {
  project: string
  env: string
  app: string
  variables: Variables
}) {
  const { busy, start } = useDeploymentAction(project)
  if (unreadable.length > 0) {
    const names = new Intl.ListFormat("en-GB").format(unreadable)
    return (
      <Band wrong>
        The panel can't read or fill in {names}. Enter {unreadable.length === 1 ? "it" : "them"} again, or the next deployment fails.
      </Band>
    )
  }
  if (readOnly || waiting === false || (waiting === null && !applies)) return null
  if (!applies) return <Band>{WAIT} Only Deploy brings them, with the newest code.</Band>
  return (
    <Band action={
      <Button disabled={busy} onClick={() => void start("deploy", { env, app, commit: applies }, env)}>Apply changes</Button>
    }>
      {waiting ? WAIT : UNKNOWN}
      <span className="block text-[13px] text-muted-foreground">Applying builds the version that is live once more, not newer code.</span>
    </Band>
  )
}

function Band({ wrong = false, action, children }: { wrong?: boolean; action?: ReactNode; children: ReactNode }) {
  return (
    <div className={cn("mb-4 flex flex-wrap items-center gap-x-3.5 gap-y-2 rounded-lg px-3.5 py-2.5", wrong ? "bg-status-err-soft" : "bg-status-live-soft")}>
      <p className="min-w-0 flex-[1_1_240px] wrap-anywhere">{children}</p>
      {action}
    </div>
  )
}
