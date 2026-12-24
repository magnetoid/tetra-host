"use client"

import { useState } from "react"

import { Button } from "@/components/ui/button"
import type { Service } from "@/contract/projects"
import { projectLink } from "@/lib/project-link"

import { RemoveService } from "./remove-service"

/** Removes a service from its own page, then opens its project. */
export function RemoveButton({ project, env, service }: { project: string; env: string; service: Service }) {
  const [asking, setAsking] = useState(false)
  return (
    <>
      <Button variant="danger" onClick={() => setAsking(true)}>Remove {service.name}</Button>
      {asking && (
        <RemoveService
          project={project} env={env} service={service} leadsTo={projectLink(project, "overview", { env })}
          onClose={() => setAsking(false)}
        />
      )}
    </>
  )
}
