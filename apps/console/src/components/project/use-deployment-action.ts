"use client"

import { useRouter } from "next/navigation"
import { useRef, useState } from "react"
import { toast } from "sonner"

import type { Deployment } from "@/contract/projects"
import { api, reasonOf } from "@/lib/api-client"
import { projectLink } from "@/lib/project-link"

/** Start something that makes a new deployment, then open it. A second click while one is open does nothing. */
export function useDeploymentAction(project: string, mainApp: string | null) {
  const router = useRouter()
  const open = useRef(false)
  const [busy, setBusy] = useState(false)

  async function start(action: "deploy" | "make-live" | `deployments/${string}/rollback`, body: object, env = "production") {
    if (open.current) return
    open.current = true
    setBusy(true)
    try {
      const { id, app } = await api<Deployment>(`/console/projects/${encodeURIComponent(project)}/${action}`, {
        method: "POST",
        body,
      })
      router.push(projectLink(project, "deployments", { env, app, mainApp, id }))
    } catch (error) {
      toast.error(reasonOf(error))
    } finally {
      open.current = false
      setBusy(false)
    }
  }
  return { busy, start }
}
