"use client"

import { List, Waypoints } from "lucide-react"
import Link from "next/link"

import { cn } from "@/lib/cn"
import { rememberView, type OverviewView } from "@/lib/overview-view"
import { projectLink } from "@/lib/project-link"

const VIEWS = [{ view: "map", label: "Map", Icon: Waypoints }, { view: "list", label: "List", Icon: List }] as const

/** The project as a map or as a list. This browser remembers the choice. */
export function OverviewSwitch({ project, env, current }: { project: string; env: string; current: OverviewView }) {
  return (
    <nav aria-label="View" className="flex w-fit rounded-md border border-border bg-background p-0.5">
      {VIEWS.map(({ view, label, Icon }) => (
        <Link
          key={view} href={projectLink(project, "overview", { env, view })} scroll={false}
          aria-current={view === current ? "page" : undefined} onClick={() => rememberView(view)}
          className={cn(
            "flex h-7 items-center gap-1.5 rounded-sm px-2.5 text-[13px]",
            view === current ? "bg-selected font-medium" : "text-muted-foreground hover:text-foreground",
          )}
        >
          <Icon aria-hidden className="size-3.5" />{label}
        </Link>
      ))}
    </nav>
  )
}
