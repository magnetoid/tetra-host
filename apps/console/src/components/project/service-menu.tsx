"use client"

import Link from "next/link"
import { useRouter } from "next/navigation"
import { useContext, useId, useState } from "react"
import { toast } from "sonner"

import { Button } from "@/components/ui/button"
import {
  DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuLabel, DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"
import type { Service } from "@/contract/projects"
import { api, reasonOf } from "@/lib/api-client"
import { panelAddress } from "@/lib/panel-address"
import { appLink } from "@/lib/project-link"

import { BesideMap } from "./beside-map"
import { RemoveService } from "./remove-service"
import { actionsFor, offWhile, type Action, type Rights } from "./service-actions"
import { StopQuestion } from "./stop-question"
import { useDeploymentAction } from "./use-deployment-action"

const DONE = { start: "started", stop: "stopped", restart: "restarted" } as const
type Press = keyof typeof DONE
const isPress = (action: Action): action is Press => action in DONE

const LABELS: Record<Action, string> = { deploy: "Deploy", restart: "Restart", stop: "Stop", start: "Start", remove: "Remove" }

function whatItDoes(action: Action, { kind }: Service): string | null {
  if (action === "deploy") return "Builds the newest code"
  if (action === "restart") return kind === "app" ? "The same version with the variables it has. Takes a few seconds" : "Takes a few seconds"
  return action === "start" && kind === "app" ? "The same version with the variables it had" : null
}

type Of = {
  project: string
  env: string
  service: Service
  rights: Rights
}

/** What this person can do with a service. `question` has to stay on the page while the menu that asked is gone. */
export function useServiceActions({ project, env, service, rights, leadsTo }: Of & {
  /** The address to open once the service is removed. */
  leadsTo?: string
}) {
  const { name, kind, ref } = service
  const router = useRouter()
  const { busy: leaving, start } = useDeploymentAction(project)
  const [pressed, setPressed] = useState(false)
  const [asking, setAsking] = useState<"stop" | "remove" | null>(null)

  async function press(action: Press) {
    if (pressed) return
    setPressed(true)
    try {
      await api(`/${kind === "app" ? "apps" : "databases"}/${encodeURIComponent(ref)}/${action}`, { method: "POST" })
      toast(`${name} is ${DONE[action]}.`)
    } catch (error) {
      toast.error(reasonOf(error))
    }
    setPressed(false)
    // Also after a refusal: somebody else may have done something with it.
    router.refresh()
  }

  const off = offWhile(service)
  return {
    actions: actionsFor(service, rights),
    /** Why some are off. */
    off,
    isOff: (action: Action) => (action === "deploy" ? leaving : isPress(action) && (off !== null || pressed)),
    act(action: Action) {
      if (action === "deploy") void start("deploy", { env, app: name }, env)
      else if (action === "stop" || action === "remove") setAsking(action)
      else void press(action)
    },
    question: asking === "stop" ? (
      <StopQuestion service={service} onStop={() => void press("stop")} onClose={() => setAsking(null)} />
    ) : asking === "remove" && (
      <RemoveService project={project} env={env} service={service} leadsTo={leadsTo} onClose={() => setAsking(null)} />
    ),
  }
}
type Actions = ReturnType<typeof useServiceActions>

/** `shown` of a service's actions in a menu, and why some are off. */
export function ActionItems({ project, env, service, doing: { off, isOff, act }, shown }: Omit<Of, "rights"> & {
  doing: Actions
  shown: Action[]
}) {
  const id = useId()
  const besideMap = useContext(BesideMap)
  const { coming } = service
  const page = coming && appLink(project, service.name, "deployments", { env, id: coming.deployment })
  return (
    <>
      {shown.map((action) => {
        const does = whatItDoes(action, service)
        // Those with a reason to be off can still be reached, or people who can't see the menu wouldn't hear it.
        const why = off !== null && isPress(action)
        return (
          <DropdownMenuItem
            key={action} disabled={!why && isOff(action)} aria-disabled={isOff(action) || undefined}
            onSelect={(event) => (why ? event.preventDefault() : act(action))}
            aria-describedby={[why && `${id}-off`, does && `${id}-${action}-does`].filter(Boolean).join(" ") || undefined}
          >
            {LABELS[action]}
            {/* Not a part of its name. */}
            {does && <span id={`${id}-${action}-does`} aria-hidden className="block text-[13px] text-muted-foreground">{does}</span>}
          </DropdownMenuItem>
        )
      })}
      {off && shown.some(isPress) && (
        <>
          <DropdownMenuLabel id={`${id}-off`} className={page ? "pb-0" : undefined}>{off}</DropdownMenuLabel>
          {page && (
            <DropdownMenuItem asChild aria-describedby={`${id}-off`}>
              <Link href={(besideMap && panelAddress(page, project)) || page} scroll={!besideMap} className="text-link">
                {coming.canCancel ? "See or cancel the deployment" : "See the deployment"}
              </Link>
            </DropdownMenuItem>
          )}
        </>
      )}
    </>
  )
}

function MenuOf({ shown, ...of }: Omit<Of, "rights"> & { doing: Actions; shown: Action[] }) {
  if (shown.length === 0) return null
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <Button aria-label={`Actions for ${of.service.name}`} className="h-8 border-transparent px-2 text-muted-foreground">
          <span aria-hidden>•••</span>
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end"><ActionItems {...of} shown={shown} /></DropdownMenuContent>
    </DropdownMenu>
  )
}

/** All that can be done with a service, in its row. */
export function ServiceMenu(of: Of) {
  const doing = useServiceActions(of)
  return (
    <>
      <MenuOf {...of} doing={doing} shown={doing.actions} />
      {doing.question}
    </>
  )
}

/** On a service's own page: what is done most as a button, and the rest beside it. Removing it has its own place there. */
export function ServiceActions(of: Of) {
  const doing = useServiceActions(of)
  const [first, ...rest] = doing.actions.filter((action) => action !== "remove")
  if (!first) return null
  return (
    <>
      <Button
        variant={first === "deploy" ? "primary" : undefined} disabled={doing.isOff(first)}
        title={(isPress(first) && doing.off) || undefined} onClick={() => doing.act(first)}
      >
        {LABELS[first]}
      </Button>
      <MenuOf {...of} doing={doing} shown={rest} />
      {doing.question}
    </>
  )
}
