"use client"

import { useRouter } from "next/navigation"
import { useState } from "react"
import { toast } from "sonner"

import { Button } from "@/components/ui/button"
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from "@/components/ui/dropdown-menu"
import type { Service } from "@/contract/projects"
import { api, reasonOf } from "@/lib/api-client"

import { RemoveService } from "./remove-service"
import { useDeploymentAction } from "./use-deployment-action"

const PAST = { start: "started", stop: "stopped", restart: "restarted" } as const

/** Where an app or a database is started, stopped and restarted. An app from Git is started by deploying it. */
function actionsOf({ kind, origin, ref }: Service): string | null {
  if (kind === "database") return `/databases/${encodeURIComponent(ref)}`
  return origin === "template" || origin === "imported" ? `/apps/${encodeURIComponent(ref)}` : null
}

/** What can be done with a service. `question` has to stay on the page while the menu that asked is gone. */
export function useServiceActions(project: string, env: string, service: Service, leadsTo?: string) {
  const { name } = service
  const path = actionsOf(service)
  const router = useRouter()
  const { busy, start } = useDeploymentAction(project)
  const [asking, setAsking] = useState(false)

  async function run(action: keyof typeof PAST) {
    try {
      await api(`${path}/${action}`, { method: "POST" })
      toast(`${name} is ${PAST[action]}.`)
      router.refresh()
    } catch (error) {
      toast.error(reasonOf(error))
    }
  }

  return {
    busy,
    /** Null for an app that isn't deployed from Git. */
    deploy: service.origin === "git" ? () => void start("deploy", { env, app: name }, env) : null,
    /** Null for an app from Git. */
    run: path ? (action: keyof typeof PAST) => void run(action) : null,
    remove: () => setAsking(true),
    question: asking && (
      <RemoveService project={project} env={env} service={service} leadsTo={leadsTo} onClose={() => setAsking(false)} />
    ),
  }
}

/** What can be done with a service, in its row and on an app's page. */
export function ServiceMenu({ project, env, service, removable = true }: {
  project: string
  env: string
  service: Service
  removable?: boolean
}) {
  const { name } = service
  const { busy, deploy, run, remove, question } = useServiceActions(project, env, service)

  return (
    <>
      <DropdownMenu>
        <DropdownMenuTrigger asChild>
          <Button aria-label={`Actions for ${name}`} className="h-8 border-transparent px-2 text-muted-foreground">
            <span aria-hidden>•••</span>
          </Button>
        </DropdownMenuTrigger>
        <DropdownMenuContent align="end">
          {removable && deploy && <DropdownMenuItem disabled={busy} onSelect={deploy}>Deploy</DropdownMenuItem>}
          {run && (["start", "stop", "restart"] as const).map((action) => (
            <DropdownMenuItem key={action} onSelect={() => run(action)}>
              {action[0].toUpperCase() + action.slice(1)}
            </DropdownMenuItem>
          ))}
          {removable && <DropdownMenuItem onSelect={remove}>Remove</DropdownMenuItem>}
        </DropdownMenuContent>
      </DropdownMenu>
      {question}
    </>
  )
}
