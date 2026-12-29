import Link from "next/link"

import type { Item } from "@/contract/plugins"
import type { ProjectDetail, Service } from "@/contract/projects"
import { formatDay, versionName } from "@/lib/format"
import { appLink, projectLink } from "@/lib/project-link"

import { placeOf } from "./service-page"
import { small, toneOf, whyNot } from "./service-state"
import { StatusDot } from "./status-dot"

/** How the project's main app is, what visitors see of it, and what is wrong with any of its services. */
export function ProjectLine({ project, pages }: { project: ProjectDetail; pages: Item[] }) {
  const { slug, environment: { slug: env }, services, mainApp } = project
  const main = services.find((s) => s.kind === "app" && s.name === mainApp)
  const said = main && !main.busy && whyNot(main)
  const problems = services.flatMap((service) => service.problems.map((problem) => ({ service, problem }))).filter((p) => p.problem !== said)
  const [first] = problems
  const place = first && placeOf(project, first.service, first.problem, pages)
  const wrong = first && `${first.service.name}: ${small(first.problem.what)}`
  return (
    <p className="mb-3 flex flex-wrap items-baseline gap-x-3 gap-y-1 text-[13px]">
      <span className="flex min-w-0 items-baseline gap-2 wrap-anywhere">
        <StatusDot tone={main ? toneOf(main) : "off"} busy={Boolean(main?.busy)} />
        <span className="min-w-0">{main ? <MainApp project={project} app={main} /> : "No app here yet."}</span>
      </span>
      {first && " "}
      {problems.length > 1 ? (
        <Link href={projectLink(slug, "overview", { env, view: "list" })} className="text-status-err underline">{`${problems.length} problems`}</Link>
      ) : place ? (
        <Link href={place} className="text-status-err wrap-anywhere underline">{wrong}</Link>
      ) : wrong && <span className="text-status-err wrap-anywhere">{wrong}</span>}
    </p>
  )
}

function MainApp({ project, app }: { project: ProjectDetail; app: Service }) {
  const { slug, environment: { slug: env }, live, services } = project
  const alone = services.filter((s) => s.kind === "app").length === 1
  const first = app.busy === "deploying" && !app.liveSince
  if (first) return `Deploying the first version${alone ? "" : ` of ${app.name}`}.`
  const how = `${inTheLine(project, app, alone)}.`
  if (app.busy === "deploying") {
    return <>{how} <Link href={appLink(slug, app.name, "deployments", { env })} className="text-link hover:underline">A new version is on its way</Link>.</>
  }
  if (app.state !== "running" || app.busy || app.origin !== "git" || !live) return how
  const name = versionName(live)
  return (
    <>
      {how}{" "}
      <Link href={appLink(slug, app.name, "deployments", { env, id: live.id })} className="inline-block max-w-[40ch] truncate align-bottom text-link hover:underline">
        {live.message === null ? name : `“${name}”`}
      </Link>
      {`, since ${formatDay(live.liveAt ?? live.createdAt)}`}
      {live.author && <> by <span className="inline-block max-w-[24ch] truncate align-bottom">{live.author}</span></>}.
    </>
  )
}

/** The words of the list, or the same about an app that has to be named. */
function inTheLine({ environment }: ProjectDetail, app: Service, alone: boolean): string {
  const production = environment.kind === "production"
  const { name, state, busy, everRan } = app
  if (state === "running" && busy !== "restoring") {
    if (alone) return production ? "Live" : "Runs"
    return production ? `${name} is live` : `${name} runs`
  }
  if (busy === "restoring") return alone ? "Being restored" : `${name} is being restored`
  const why = whyNot(app)
  if (why) return alone ? why.what : `${name} ${small(why.what)}`
  if (!everRan) return alone ? "Nothing is live yet" : `${name} isn't live yet`
  if (alone) return state === "stopped" ? "Stopped" : "Can't be checked now"
  return state === "stopped" ? `${name} is stopped` : `${name} can't be checked now`
}
