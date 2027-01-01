"use client"

import Link from "next/link"
import { useEffect, useState } from "react"

import { Problem } from "@/components/ui/alert"
import { Loading, Skeleton } from "@/components/ui/skeleton"
import type { Activity, ActivityEvent, Team } from "@/contract/team"
import { api, reasonOf } from "@/lib/api-client"
import { formatDayTime } from "@/lib/format"
import { projectLink } from "@/lib/project-link"

import { describe } from "./activity-words"

/** The newest changes in the project, over a corner of the map. */
export function MapActivity({ project, team }: { project: string; team: string }) {
  const [events, setEvents] = useState<ActivityEvent[] | null>(null)
  const [names, setNames] = useState<Record<string, string>>({})
  const [problem, setProblem] = useState("")

  useEffect(() => {
    let wanted = true
    api<Activity>(`/console/activity?${new URLSearchParams({ project, limit: "10" })}`).then(
      (activity) => wanted && setEvents(activity.events),
      (error) => wanted && setProblem(reasonOf(error)),
    )
    // Without the names there are still the emails.
    api<Team>("/team").then(
      ({ members }) => wanted && setNames(Object.fromEntries(members.map((m) => [m.email, m.full_name || m.email]))),
      () => {},
    )
    return () => {
      wanted = false
    }
  }, [project])

  return (
    <section
      aria-label="Activity"
      className="absolute top-14 right-3 z-10 flex max-h-[calc(100%-68px)] w-[320px] max-w-[calc(100%-24px)] flex-col rounded-xl border border-border bg-popover text-[13px] text-popover-foreground shadow-md"
    >
      <div className="min-h-0 flex-1 overflow-y-auto px-3.5 py-2" tabIndex={0} role="group" aria-label="Newest changes">
        {problem ? <Problem className="py-1">{problem}</Problem>
          : !events ? <Loading><Skeleton className="w-4/5" /><Skeleton className="w-3/5" /></Loading>
          : events.length === 0 ? <p className="py-1 text-muted-foreground">Nothing has happened yet.</p>
          : (
            <ul className="divide-y divide-border">
              {events.map((event) => (
                <li key={event.id} className="py-2 wrap-anywhere">
                  <span className="font-medium">{names[event.actor] ?? event.actor}</span>
                  {event.through && ` through ${event.through}`} {describe(event, team)}
                  <time dateTime={event.at} className="block text-muted-foreground">{formatDayTime(event.at)}</time>
                </li>
              ))}
            </ul>
          )}
      </div>
      <div className="border-t border-border px-3.5 py-2">
        <Link href={projectLink(project, "activity")} className="text-link underline">All activity</Link>
      </div>
    </section>
  )
}
