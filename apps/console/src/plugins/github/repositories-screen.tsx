import { GitBranch } from "lucide-react"
import Link from "next/link"

import { Alert } from "@/components/ui/alert"
import { Button } from "@/components/ui/button"
import { Empty } from "@/components/ui/empty"
import type { GitHubOfTeam, GitHubRepositories } from "@/contract/github"
import { api } from "@/lib/api-server"

import type { GitSourceProps } from "../registry"
import { ConnectButton } from "./connect-button"
import { News } from "./news"
import { RepositoryList } from "./repository-list"

export const isReady = async () => (await api<GitHubOfTeam>("/github")).ready

/** The team's repositories at GitHub. One click makes an app from one and deploys it. */
export async function RepositoriesScreen({ role, ...place }: GitSourceProps) {
  const { ready, connections } = await api<GitHubOfTeam>("/github")
  const canChange = role !== "member"
  if (!ready) {
    return (
      <Empty
        icon={GitBranch} title="GitHub isn't set up yet"
        action={role === "platform_admin" && <Button asChild variant="primary"><Link href="/admin/github">Set up GitHub</Link></Button>}
      >
        A platform admin does that once for everybody. Until then, use the address of a repository.
      </Empty>
    )
  }
  if (connections.length === 0) {
    return (
      <>
        <News />
        <Empty icon={GitBranch} title="Connect GitHub" action={canChange && <ConnectButton variant="primary" label="Connect GitHub" />}>
          {canChange
            ? "You choose there which repositories the panel may read. Then you deploy one with a click, and every push after that by itself."
            : "An owner or admin of your team can connect it. Then your repositories are listed here."}
        </Empty>
      </>
    )
  }
  const paused = connections.filter((c) => c.suspended).map((c) => c.account)
  return (
    <>
      <News />
      {paused.length > 0 && (
        <Alert tone="warn" className="mb-5">{`The panel's access to ${paused.join(", ")} is paused at GitHub, so its repositories are missing here.`}</Alert>
      )}
      <RepositoryList
        {...place} start={await api<GitHubRepositories>("/github/repositories")} canChange={canChange}
        actions={canChange && (
          <>
            <ConnectButton label="Refresh the list" />
            <ConnectButton choose label="Choose repositories" />
          </>
        )}
      />
    </>
  )
}
