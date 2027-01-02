import Link from "next/link"

import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import type { GitHubOfTeam } from "@/contract/github"
import { api } from "@/lib/api-server"
import { getCapabilities } from "@/lib/capabilities"
import { formatDay } from "@/lib/format"

import { ConnectButton } from "./connect-button"
import { Disconnect } from "./disconnect"
import { News } from "./news"

const count = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`

/** The accounts at GitHub that a team connected. */
export async function TeamScreen() {
  const [{ ready, connections }, { person }] = await Promise.all([api<GitHubOfTeam>("/github"), getCapabilities()])
  const canChange = person.role !== "member"
  return (
    <section className="max-w-[720px]">
      <h2 className="mb-1.5 text-base font-semibold">GitHub</h2>
      <p className="mb-5 max-w-[560px] text-muted-foreground">
        The panel reads the repositories that you choose at GitHub, and deploys their apps on every push. It never changes your code.
      </p>
      <News />
      {!ready ? (
        <p className="text-muted-foreground">
          {"GitHub isn't set up on this panel yet. "}
          {person.role === "platform_admin" ? <Link href="/admin/github" className="text-link hover:underline">Set up GitHub</Link> : "A platform admin does that once."}
        </p>
      ) : (
        <>
          {connections.length === 0 ? <p className="text-muted-foreground">Your team hasn't connected GitHub yet.</p> : (
            <ul aria-label="Connected accounts" className="divide-y divide-border border-y border-border">
              {connections.map((c) => (
                <li key={c.id} className="flex flex-wrap items-center gap-x-4 gap-y-1 py-3">
                  <div className="min-w-0 flex-1 basis-48">
                    <p className="flex flex-wrap items-center gap-x-2 gap-y-1">
                      <span className="font-medium wrap-anywhere">{c.account}</span>
                      {c.suspended && <Badge tone="warn">Paused at GitHub</Badge>}
                    </p>
                    <p className="text-[13px] wrap-anywhere text-muted-foreground">
                      {`${count(c.repositories, "repository", "repositories")}, connected ${formatDay(c.connectedAt)} by ${c.connectedBy} as ${c.githubLogin}`}
                    </p>
                    {c.apps.length > 0 && <p className="text-[13px] wrap-anywhere text-muted-foreground">{`Apps: ${c.apps.join(", ")}`}</p>}
                    {c.leftOut > 0 && (
                      <p className="text-[13px] text-muted-foreground">
                        {`${count(c.leftOut, "repository was", "repositories were")} left out, because ${c.githubLogin} doesn't administer ${c.leftOut === 1 ? "it" : "them"}.`}
                      </p>
                    )}
                  </div>
                  {canChange && <Disconnect id={c.id} account={c.account} apps={c.apps} />}
                </li>
              ))}
            </ul>
          )}
          {canChange ? (
            <div className="mt-5 flex flex-wrap gap-2.5">
              {connections.length === 0 ? <ConnectButton variant="primary" label="Connect GitHub" /> : (
                <>
                  <Button asChild variant="primary"><Link href="/new/project">Deploy a repository</Link></Button>
                  <ConnectButton label="Refresh the list" />
                  <ConnectButton choose label="Choose repositories or another account" />
                </>
              )}
            </div>
          ) : <p className="mt-5 text-[13px] text-muted-foreground">Only team owners and admins can change this.</p>}
        </>
      )}
    </section>
  )
}
