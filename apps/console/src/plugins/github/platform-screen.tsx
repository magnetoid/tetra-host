import { Alert } from "@/components/ui/alert"
import type { GitHubSetup } from "@/contract/github"
import { api } from "@/lib/api-server"
import { formatDayTime } from "@/lib/format"

import { News } from "./news"
import { SetUp } from "./set-up"

/** The panel's own app at GitHub, which all teams connect through. */
export async function PlatformScreen() {
  const setup = await api<GitHubSetup>("/admin/github")
  const { ready, problem, broken, moved, teams, apps } = setup
  return (
    <section className="max-w-[640px]">
      <h2 className="mb-1.5 text-base font-semibold">GitHub</h2>
      <p className="mb-5 text-muted-foreground">
        The panel gets an app of its own at GitHub. Teams connect through it with one click, and every push is deployed.
      </p>
      <News />
      {ready ? (
        <>
          {broken && <Alert tone="error" className="mb-5">GitHub doesn't take the panel's key any more. Set it up again.</Alert>}
          {moved && (
            <Alert tone="warn" className="mb-5">The panel has another address now than the one GitHub knows, so pushes don't arrive. Change the addresses of the app at GitHub, or set it up again.</Alert>
          )}
          <dl className="grid grid-cols-[minmax(90px,auto)_minmax(0,1fr)] gap-x-6 gap-y-2.5">
            {[
              ["App", <a key="app" href={setup.address} target="_blank" rel="noreferrer" className="text-link hover:underline">{setup.name}</a>],
              ["Owner", setup.owner],
              ["Set up", setup.madeAt && formatDayTime(setup.madeAt)],
              ["Last heard", setup.heardAt ? formatDayTime(setup.heardAt) : "Nothing yet. GitHub reports the next push."],
              ["Used by", `${teams} ${teams === 1 ? "team" : "teams"}, ${apps} ${apps === 1 ? "app" : "apps"}`],
            ].map(([name, value]) => (
              <div key={String(name)} className="contents"><dt className="text-muted-foreground">{name}</dt><dd className="wrap-anywhere">{value}</dd></div>
            ))}
          </dl>
          <div className="mt-7"><SetUp again={{ teams, apps }} /></div>
        </>
      ) : problem ? (
        <Alert tone="warn">{problem}</Alert>
      ) : (
        <>
          <p className="mb-5 text-muted-foreground">
            GitHub asks you to name the app and sends you back here. It may read the code of repositories that people choose, hear of pushes and show deployments. It can't change code.
          </p>
          <SetUp />
        </>
      )}
    </section>
  )
}
