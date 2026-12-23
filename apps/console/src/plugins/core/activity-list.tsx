"use client"

import { useState } from "react"
import { toast } from "sonner"

import { Button } from "@/components/ui/button"
import type { Activity, ActivityEvent } from "@/contract/team"
import { api, reasonOf } from "@/lib/api-client"
import { formatDay, formatDayTime } from "@/lib/format"

import { describe } from "./activity-words"

/** The team's events by day, with older ones on request. */
export function ActivityList({
  first,
  names,
  teamSlug,
}: {
  first: Activity
  /** Full names by email, for the people still in the team. */
  names: Record<string, string>
  teamSlug: string
}) {
  const [events, setEvents] = useState(first.events)
  const [more, setMore] = useState(first.more)
  const [busy, setBusy] = useState(false)

  async function older() {
    setBusy(true)
    try {
      const last = events.at(-1)
      const page = await api<Activity>(`/console/activity?${new URLSearchParams({ before: last?.at ?? "" })}`)
      setEvents([...events, ...page.events])
      setMore(page.more)
    } catch (error) {
      toast.error(reasonOf(error))
    } finally {
      setBusy(false)
    }
  }

  if (events.length === 0) return <p className="text-muted-foreground">Nothing has happened yet. Changes show up here as people make them.</p>

  const days = new Map<string, ActivityEvent[]>()
  for (const event of events) days.set(formatDay(event.at), [...(days.get(formatDay(event.at)) ?? []), event])
  return (
    <div className="grid max-w-[760px] gap-6">
      {[...days].map(([day, list]) => (
        <section key={day} aria-label={day}>
          <h2 className="mb-1.5 text-[13px] font-medium text-muted-foreground">{day}</h2>
          <ul className="rows-arrive divide-y divide-border border-y border-border">
            {list.map((event) => (
              <li key={event.id} className="flex items-baseline gap-3 py-2.5">
                <p className="min-w-0 flex-1 wrap-anywhere">
                  <span className="font-medium">{names[event.actor] ?? event.actor}</span> {describe(event, teamSlug)}
                </p>
                <time dateTime={event.at} className="shrink-0 text-[13px] text-muted-foreground tabular-nums">
                  {formatDayTime(event.at).split(", ")[1]}
                </time>
              </li>
            ))}
          </ul>
        </section>
      ))}
      {more && (
        <div>
          <Button onClick={older} disabled={busy}>{busy ? "Loading…" : "Show older"}</Button>
        </div>
      )}
    </div>
  )
}
