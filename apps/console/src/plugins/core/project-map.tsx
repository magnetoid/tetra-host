"use client"

import dynamic from "next/dynamic"
import { useRouter } from "next/navigation"
import { useState, type KeyboardEvent, type ReactNode } from "react"

import { BesideMap } from "@/components/project/beside-map"
import { useRefresh } from "@/components/project/use-refresh-while"
import { Button } from "@/components/ui/button"
import { Loading, Skeleton } from "@/components/ui/skeleton"
import { cn } from "@/lib/cn"
import { projectLink } from "@/lib/project-link"

import { MapActivity } from "./map-activity"
import type { MapProps } from "./map-canvas"
import { MapPanel } from "./map-panel"

/** What draws the map is a big part of the panel, so only this page loads it, and only in the browser. */
const MapCanvas = dynamic(() => import("./map-canvas"), {
  ssr: false,
  loading: () => <div className="flex-1 p-5"><Loading><Skeleton className="w-1/4" /></Loading></div>,
})

const QUICK = 3000
const SLOW = 30_000

const isField = (element: HTMLElement) => element.matches("input, textarea, select, [contenteditable]")

/** The project as a map, as wide as the window, with the pages of the open service beside it. */
export function ProjectMap({ head, note, team, panel, children, ...map }: MapProps & {
  head: ReactNode
  note: string
  /** The team's slug. */
  team: string
  /** What is open: its name and its own page. `children` is what it shows. */
  panel: { title: string; page: string } | null
  children?: ReactNode
}) {
  const { project, env } = map
  useRefresh(map.cards.some((c) => c.service?.deploying) ? QUICK : SLOW)
  const router = useRouter()
  const [activity, setActivity] = useState(false)
  const close = () => router.push(projectLink(project, "overview", { env }), { scroll: false })

  function press(event: KeyboardEvent<HTMLDivElement>) {
    if (event.key !== "Escape" || event.defaultPrevented) return
    const from = event.target as HTMLElement
    // Dialogs and menus are elsewhere in the page, and what somebody typed isn't thrown away.
    if (!event.currentTarget.contains(from) || isField(from)) return
    if (panel) close()
    else setActivity(false)
  }

  return (
    <BesideMap value={true}>
      <section
        aria-label="Map" data-wide
        className="flex h-[max(480px,calc(100dvh-224px))] flex-col overflow-hidden rounded-2xl border border-border"
      >
        <div className="flex flex-wrap items-center gap-x-4 gap-y-1 border-b border-border bg-background px-3 py-2">
          <div>{head}</div>
          {note && <p className="min-w-0 text-[13px] text-muted-foreground">{note}</p>}
          <Button aria-expanded={activity} onClick={() => setActivity(!activity)} className="ml-auto h-8 text-[13px]">Activity</Button>
        </div>
        <div className="relative flex min-h-0 flex-1" onKeyDown={press}>
          <div className={cn("relative flex min-w-0 flex-1", panel && "max-[900px]:hidden")}>
            <MapCanvas {...map} />
            {activity && <MapActivity project={project} team={team} />}
          </div>
          {panel && <MapPanel project={project} {...panel} onClose={close}>{children}</MapPanel>}
        </div>
      </section>
    </BesideMap>
  )
}
