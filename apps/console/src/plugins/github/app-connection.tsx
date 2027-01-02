import { Alert } from "@/components/ui/alert"
import type { AppOnGitHub } from "@/contract/github"
import { api } from "@/lib/api-server"
import { getCapabilities } from "@/lib/capabilities"
import { ApiError } from "@/lib/errors"

import type { AppScreenProps } from "../registry"
import { ConnectButton } from "./connect-button"
import { MoveOver, PushChoices } from "./app-connection-form"
import { News } from "./news"

/** Whether an app is read through the team's connection with GitHub, and what a push does then. */
export async function AppConnection({ project, app }: AppScreenProps) {
  const path = `/console/projects/${encodeURIComponent(project.slug)}/github?${new URLSearchParams({ env: project.environment.slug, app })}`
  let now: AppOnGitHub
  try {
    now = await api<AppOnGitHub>(path)
  } catch (error) {
    // A preview follows its app.
    if (error instanceof ApiError && error.status < 500) return null
    throw error
  }
  const canChange = (await getCapabilities()).person.role !== "member"
  const { ready, linked, repository, problem, note, canLink } = now
  if (!linked && !(ready && repository)) return null
  return (
    <section aria-labelledby="github" className="mt-8 border-t border-border pt-6">
      <h3 id="github" className="mb-1 font-semibold">GitHub</h3>
      <News />
      {linked ? (
        <>
          <p className="wrap-anywhere text-muted-foreground">{`This app is made from ${repository}, which the panel reads through your team's connection.`}</p>
          {problem && (
            <Alert tone="error" className="mt-3" action={canChange && ready && <ConnectButton label="Connect GitHub" />}>{problem}</Alert>
          )}
          {note && <Alert tone="warn" className="mt-3" title="The last push wasn't deployed">{note}</Alert>}
          <PushChoices path={path} pushes={now.pushes} previews={now.previews} canChange={canChange} />
        </>
      ) : (
        <>
          <p className="text-muted-foreground">
            {canLink?.fresh
              ? "Your team connected GitHub, so this app needs neither a key nor a webhook of its own."
              : "Connect GitHub, and this app needs neither a key nor a webhook of its own."}
          </p>
          {canChange && <div className="mt-4">{canLink?.fresh ? <MoveOver path={path} /> : <ConnectButton label="Connect GitHub" />}</div>}
        </>
      )}
    </section>
  )
}
