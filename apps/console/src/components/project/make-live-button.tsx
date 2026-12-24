"use client"

import { Button } from "@/components/ui/button"

import { useDeploymentAction } from "./use-deployment-action"

export function MakeLiveButton({ project, env }: { project: string; env: string }) {
  const { busy, start } = useDeploymentAction(project)
  return (
    <Button disabled={busy} onClick={() => start("make-live", { env })}>
      Make it live
    </Button>
  )
}
