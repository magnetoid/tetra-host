"use client"

import { Button } from "@/components/ui/button"

import { useDeploymentAction } from "./use-deployment-action"

export function DeployButton({
  project,
  env,
  app,
  mainApp,
  label,
}: {
  project: string
  env: string
  app: string
  mainApp: string | null
  label: string
}) {
  const { busy, start } = useDeploymentAction(project, mainApp)
  return (
    <Button
      variant="primary"
      disabled={busy}
      title={label}
      className="max-w-64 min-w-0 shrink"
      onClick={() => start("deploy", { env, app }, env)}
    >
      <span className="truncate">{label}</span>
    </Button>
  )
}
