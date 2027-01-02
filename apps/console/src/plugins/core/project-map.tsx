"use client"

import dynamic from "next/dynamic"
import { useRouter } from "next/navigation"
import { useEffect, useRef, useState, type KeyboardEvent, type ReactNode } from "react"

import { BesideMap } from "@/components/project/beside-map"
import { useStaysCurrent } from "@/components/project/use-refresh-while"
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

const isField = (element: HTMLElement) => element.matches("input, textarea, select, [contenteditable]")

/** The project as a map, as wide as the window, with the pages of the open service beside it. */
export function ProjectMap({ head, note, team, panel, children, ...map }: MapProps & {
  head: ReactNode
  note: string
  /** The team's slug. Null for somebody who can't read what changed. */
  team: string | null
  /** What is open: its name, its own page and what of it is shown. `children` is that. */
  panel: { title: string; page: string; address: string } | null
  children?: ReactNode
}) {
  const { project, env } = map
  useStaysCurrent(map.cards.some((c) => c.service?.busy))
  const router = useRouter()
  const [activity, setActivity] = useState(false)
  const close = () => router.push(projectLink(project, "overview", { env, view: "map" }), { scroll: false })

  function press(event: KeyboardEvent<HTMLDivElement>) {
    if (event.key !== "Escape" || event.defaultPrevented) return
    const from = event.target as HTMLElement
    // Dialogs and menus are elsewhere in the page, and what somebody typed isn't thrown away.
    if (!event.currentTarget.contains(from) || isField(from)) return
    leave()
  }

  const ground = useRef<HTMLDivElement>(null)
  function leave() {
    // A log that fills the screen has made the map inert, and ends that itself.
    if (ground.current?.closest("[inert]")) return
    if (panel) close()
    else setActivity(false)
  }

  // After a click on the ground nothing has the keyboard, and the map doesn't hear it. On the document, which comes before
  // the window, where a log in full screen listens.
  useEffect(() => {
    const onKey = (event: globalThis.KeyboardEvent) => {
      if (event.key === "Escape" && !event.defaultPrevented && event.target === document.body) leave()
    }
    document.addEventListener("keydown", onKey)
    return () => document.removeEventListener("keydown", onKey)
  })

  return (
    <BesideMap value={true}>
      <section
        aria-label="Map" data-wide
        // From edge to edge, under the tabs, with the top of what comes after it in sight.
        className="-mx-4 -mt-6 flex h-[max(480px,calc(100dvh-224px))] flex-col overflow-hidden border-b border-border wide:-mx-8 wide:-mt-8"
      >
        <div className="relative flex min-h-0 flex-1" onKeyDown={press}>
          <div ref={ground} className={cn("relative flex min-w-0 flex-1", panel && "max-[900px]:hidden")}>
            <MapCanvas {...map} />
            {/* They float over the map, which goes on between them. */}
            <div className="pointer-events-none absolute inset-x-3 top-3 z-10 flex items-start gap-3 *:pointer-events-auto">
              <div className="shrink-0">{head}</div>
              {note && <p className="min-w-0 rounded-md bg-background px-2 py-1.5 text-[13px] text-muted-foreground">{note}</p>}
              {team && <Button aria-expanded={activity} onClick={() => setActivity(!activity)} className="ml-auto h-8.5 shrink-0 bg-background text-[13px]">Activity</Button>}
            </div>
            {activity && team && <MapActivity project={project} team={team} />}
          </div>
          {panel && <MapPanel project={project} {...panel} onClose={close}>{children}</MapPanel>}
        </div>
      </section>
    </BesideMap>
  )
}
