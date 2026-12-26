"use client"

import { useRouter } from "next/navigation"
import { useContext, useRef, useState, useTransition } from "react"
import { toast } from "sonner"

import type { Deployment } from "@/contract/projects"
import { api, reasonOf } from "@/lib/api-client"
import { panelAddress } from "@/lib/panel-address"
import { appLink } from "@/lib/project-link"

import { BesideMap } from "./beside-map"

/** Start something that makes a new deployment, then open it. A second click while one is open does nothing. */
export function useDeploymentAction(project: string) {
  const router = useRouter()
  const besideMap = useContext(BesideMap)
  const open = useRef(false)
  const [sending, setSending] = useState(false)
  // Stays busy until the new page is there, or a quick second click would start another one.
  const [leaving, leave] = useTransition()

  async function start(action: "deploy" | "make-live" | `deployments/${string}/rollback`, body: object, env = "production") {
    if (open.current || leaving) return
    open.current = true
    setSending(true)
    try {
      const { id, app } = await api<Deployment>(`/console/projects/${encodeURIComponent(project)}/${action}`, {
        method: "POST",
        body,
      })
      const page = appLink(project, app, "deployments", { env, id })
      const beside = besideMap && panelAddress(page, project)
      leave(() => (beside ? router.push(beside, { scroll: false }) : router.push(page)))
    } catch (error) {
      toast.error(reasonOf(error))
    } finally {
      open.current = false
      setSending(false)
    }
  }
  return { busy: sending || leaving, start }
}
