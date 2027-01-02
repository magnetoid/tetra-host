import Link from "next/link"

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
          {teams === 0 && (
            <p className="mt-5">Next: <Link href="/settings/github" className="text-link hover:underline">connect your team's GitHub</Link>. Other teams do the same in their Settings.</p>
          )}
          <section aria-labelledby="again" className="mt-9 border-t border-border pt-6">
            <h3 id="again" className="font-semibold">Set up again</h3>
            <p className="mt-1 mb-4 text-muted-foreground">Only when the app was deleted at GitHub, or should belong to somebody else. Every team has to connect again.</p>
            <SetUp again={{ teams, apps }} />
          </section>
        </>
      ) : problem ? (
        <Alert tone="warn">{problem}</Alert>
      ) : (
        <>
          <h3 className="mb-2 font-semibold">You do this once</h3>
          <ol className="mb-5 grid list-decimal gap-1.5 pl-5 marker:text-muted-foreground">
            <li>Press the button below. GitHub opens with everything filled in.</li>
            <li>Press "Create GitHub App" there. It brings you back here.</li>
            <li>Each team connects its own GitHub and chooses repositories.</li>
          </ol>
          <p className="mb-5 text-muted-foreground">The panel can then read the repositories that people choose and show their deployments at GitHub. It can't change code.</p>
          <SetUp />
        </>
      )}
    </section>
  )
}
