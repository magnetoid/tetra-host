import { StarIcon } from "lucide-react"
import Link from "next/link"

import { Button } from "@/components/ui/button"
import { Empty } from "@/components/ui/empty"
import { Cell, Row, Table } from "@/components/ui/table"
import { number } from "@/components/ui/totals"
import type { PopularApp, PopularApps } from "@/contract/templates"
import { formatDayTime } from "@/lib/format"

import { marketplaceLink } from "./address"
import { AppLogo } from "./app-logo"
import { HideRepo, LIST_ID } from "./hide-repo"

export type PopularList = "today" | "top"

/** What is popular on GitHub among the apps that people host themselves. Ours can be installed, the others only looked at. */
export function Popular({ list, found, from, mayHide }: {
  list: PopularList; found: PopularApps; from: Record<string, string | undefined>; mayHide: boolean
}) {
  const { counted_at, hidden } = found
  if (!counted_at) {
    return <Empty icon={StarIcon} title="Nothing was counted yet">Stars on GitHub are counted once a day, the first time within an hour.</Empty>
  }
  const apps = found[list]
  return (
    <div className="grid grid-cols-[minmax(0,1fr)] gap-4">
      <p id={LIST_ID} tabIndex={-1} className="text-muted-foreground outline-none">
        {list === "today" ? "The apps that got the most stars on GitHub in a day." : "The apps to host yourself that have the most stars on GitHub."}{" "}
        Counted {formatDayTime(counted_at)}. We have only checked the apps that have an Install button.
      </p>
      {apps.length
        ? (
          <Table label={list === "today" ? "Popular today" : "Top 100"} columns={["App", "Stars", "In a day", "Actions"]}>
            {apps.map((app, i) => <AppRow key={app.repo} app={app} place={i + 1} from={from} mayHide={mayHide} />)}
          </Table>
        )
        : list === "today"
          ? <Empty icon={StarIcon} title="Nothing for today yet">This list needs two counts, a day apart.</Empty>
          : <Empty icon={StarIcon} title="No apps in this list" />}
      {hidden.length > 0 && (
        <section className="grid gap-2">
          <h2 className="text-base font-semibold">Hidden from everybody</h2>
          <ul className="grid gap-2">
            {hidden.map((repo) => (
              <li key={repo} className="flex flex-wrap items-center gap-3">
                <span className="wrap-anywhere text-muted-foreground">{repo}</span>
                <HideRepo repo={repo} name={repo} hidden />
              </li>
            ))}
          </ul>
        </section>
      )}
    </div>
  )
}

const NEW_TAB = <span className="sr-only"> (opens in a new tab)</span>

function AppRow({ app, place, from, mayHide }: { app: PopularApp; place: number; from: Record<string, string | undefined>; mayHide: boolean }) {
  const onGitHub = { href: `https://github.com/${app.repo}`, target: "_blank", rel: "noreferrer" }
  const here = app.app ? marketplaceLink(from, app.app) : null
  return (
    <Row>
      <Cell className="w-full @2xl:w-auto">
        <div className="flex items-start gap-3">
          <span className="w-6 shrink-0 pt-2 text-right text-[13px] text-muted-foreground tabular-nums">{place}</span>
          <AppLogo app={app} />
          <div className="min-w-0">
            {here
              ? <Link href={here} prefetch={false} scroll={false} className="font-medium hover:underline">{app.name}</Link>
              : <a {...onGitHub} className="font-medium hover:underline">{app.name}{NEW_TAB}</a>}
            {app.category && <span className="ml-2 text-[13px] text-muted-foreground">{app.category}</span>}
            {!here && <p className="text-[13px] wrap-anywhere text-muted-foreground">{app.repo}</p>}
            {app.description && <p className="line-clamp-2 text-[13px] text-muted-foreground">{app.description}</p>}
          </div>
        </div>
      </Cell>
      <Cell className="whitespace-nowrap tabular-nums">{number.format(app.stars)}<span className="@2xl:sr-only"> stars</span></Cell>
      <Cell className="whitespace-nowrap tabular-nums">{inADay(app.gained)}{app.gained !== null && <span className="@2xl:sr-only"> in a day</span>}</Cell>
      <Cell>
        <div className="flex flex-wrap items-center gap-2 @2xl:justify-end">
          <Button asChild variant={here ? "primary" : "secondary"}>
            {here
              ? <Link href={here} prefetch={false} scroll={false} aria-label={`Install ${app.name}`}>Install</Link>
              : <a {...onGitHub} aria-label={`View on GitHub: ${app.repo} (opens in a new tab)`}>View on GitHub</a>}
          </Button>
          {mayHide && <HideRepo repo={app.repo} name={here ? app.name : app.repo} />}
        </div>
      </Cell>
    </Row>
  )
}

function inADay(gained: number | null): string {
  if (gained === null) return "Not known yet"
  return gained < 0 ? `−${number.format(-gained)}` : `+${number.format(gained)}`
}
