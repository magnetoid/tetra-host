"use client"

import { Button } from "@/components/ui/button"

import { useDeploymentAction } from "./use-deployment-action"

export function MakeLiveButton({ project, env, mainApp }: { project: string; env: string; mainApp: string | null }) {
  const { busy, start } = useDeploymentAction(project, mainApp)
  return (
    <Button disabled={busy} onClick={() => start("make-live", { env })}>
      Make it live
    </Button>
  )
}
