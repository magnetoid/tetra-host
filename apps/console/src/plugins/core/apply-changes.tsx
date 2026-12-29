"use client"

import { useRef, useState, type ReactNode } from "react"
import { toast } from "sonner"

import { useDeploymentAction } from "@/components/project/use-deployment-action"
import { Button } from "@/components/ui/button"
import type { Variables } from "@/contract/projects"
import { reasonOf } from "@/lib/api-client"
import { cn } from "@/lib/cn"

const WAIT = "Your changes wait. The app gets them with its next deployment, not with a restart."
const UNKNOWN = "If you changed something, the app gets it with its next deployment, not with a restart."

/** Whether an app has the variables that are saved, and what brings them. Nothing when it has. */
export function ApplyChanges({ project, env, app, variables: { waiting, applies, unreadable, readOnly }, readAgain, onGone }: {
  project: string
  env: string
  app: string
  variables: Variables
  readAgain: () => Promise<Variables>
  /** The button that was just pressed isn't there any more, because there is nothing it could apply. */
  onGone: () => void
}) {
  const { busy, start } = useDeploymentAction(project)
  const pressed = useRef(false)
  const [applying, setApplying] = useState(false)

  /** Another version may be live by now, or it brought the changes, so that is asked first. */
  async function apply() {
    if (pressed.current) return
    pressed.current = true
    setApplying(true)
    try {
      const now = await readAgain()
      if (now.waiting !== false && now.applies) return await start("deploy", { env, app, commit: now.applies }, env)
      if (now.waiting === false) toast("The app has your changes already.")
      onGone()
    } catch (error) {
      toast.error(reasonOf(error))
    } finally {
      pressed.current = false
      setApplying(false)
    }
  }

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
      <Button disabled={applying || busy} onClick={() => void apply()}>Apply changes</Button>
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
