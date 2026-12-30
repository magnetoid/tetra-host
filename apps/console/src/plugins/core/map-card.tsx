"use client"

import { Handle, Position, type Node, type NodeProps } from "@xyflow/react"
import { Box, Database, HardDrive, Package } from "lucide-react"
import Link from "next/link"
import { createContext, memo, useContext, type ReactNode } from "react"

import { Said, type ServiceRow } from "@/components/project/service-group"
import { small } from "@/components/project/service-state"
import { StatusDot } from "@/components/project/status-dot"
import type { Service } from "@/contract/projects"
import { cn } from "@/lib/cn"

/** A card as the server puts it together. `id` is the key of its place. */
export type MapCard = {
  id: string
  name: string
  /** What it is, in a word: "app", "database", or what its plugin calls it. */
  what: string
  icon?: ReactNode
  detail: ReactNode
  /** Where a click leads: beside the map for a service, elsewhere for the rest. */
  href: string | null
  state?: ServiceRow["state"]
  data: string[]
  /** The app or database it is. Without one for what a plugin adds. */
  service?: Service
  /** Where its log lines are. For apps that ran. */
  logs?: string
}

const CARD = 96
/** For a second sentence, such as which version still runs. */
const MORE = 20
const STRIP = 32
const STRIPS = 3

/** Many names of data take no more room than three. */
const strips = (data: string[]) =>
  data.length > STRIPS ? [...data.slice(0, STRIPS - 1), `${data.length - STRIPS + 1} more`] : data

/** There is room for two sentences. */
const sentences = ({ state }: MapCard) => state?.words.slice(0, 2) ?? []
const boxOf = (card: MapCard) => CARD + (sentences(card).length > 1 ? MORE : 0)

export const heightOf = (card: MapCard) => boxOf(card) + STRIP * strips(card.data).length

/** What a screen reader says for a card. */
export function spoken({ name, what, state, data }: MapCard, uses: string[]): string {
  return [
    name, small(what), ...(state?.words ?? []).map((w) => small(w.text)),
    data.length > 0 && `keeps ${data.join(" and ")}`, uses.length > 0 && `uses ${uses.join(" and ")}`,
  ].filter(Boolean).join(", ")
}

/** The id in the page of what has the keyboard when it is on a card. */
export const elementOf = ({ id }: MapCard) => `card-${id}`

export type CardNode = Node<{ card: MapCard; label: string; open: boolean; moving: boolean }, "card">

type Doings = {
  /** Opens the card's menu at a point of the window. */
  menu: (id: string, x: number, y: number) => void
  point: (id: string | null) => void
}
export const MapDoings = createContext<Doings>({ menu: () => {}, point: () => {} })

export const CardOnMap = memo(function CardOnMap({ data: { card, label, open, moving } }: NodeProps<CardNode>) {
  const { menu, point } = useContext(MapDoings)
  const { id, name, detail, state, service, href } = card
  const Icon = service?.kind === "database" ? Database : service?.origin === "git" ? Box : Package
  const about = {
    id: elementOf(card), "data-card": id, "aria-label": label, draggable: false,
    onFocus: () => point(id), onBlur: () => point(null),
    className: "absolute inset-0 rounded-2xl",
  }
  return (
    <div
      // The library lets the pointer through cards that nobody may move.
      className="group relative text-[13px]" style={{ pointerEvents: "auto" }}
      onMouseEnter={() => point(id)} onMouseLeave={() => point(null)}
      onContextMenu={(event) => {
        event.preventDefault()
        event.stopPropagation()
        // From the keyboard there is no pointer, so the menu opens at the card.
        const box = event.currentTarget.getBoundingClientRect()
        const byKey = event.clientX === 0 && event.clientY === 0
        menu(id, byKey ? box.left + 40 : event.clientX, byKey ? box.top + 40 : event.clientY)
      }}
    >
      <Handle type="target" position={Position.Left} isConnectable={false} className="opacity-0" />
      <Handle type="source" position={Position.Right} isConnectable={false} className="opacity-0" />
      <div
        className={cn(
          "relative flex flex-col justify-between rounded-2xl border bg-card px-3.5 py-3 text-card-foreground shadow-xs transition-[border-color,box-shadow] group-hover:border-past",
          state?.tone === "error" ? "border-status-err/50" : "border-border",
          (open || moving) && "border-primary ring-1 ring-primary",
          moving && "border-dashed",
        )}
        style={{ height: boxOf(card) }}
      >
        {href ? <Link href={href} scroll={false} prefetch={false} aria-current={open || undefined} {...about} /> : <span role="group" tabIndex={0} {...about} />}
        <div aria-hidden className="flex items-start gap-2.5 pr-7">
          <span className="mt-0.5 text-muted-foreground [&>svg]:size-4">{card.icon ?? <Icon />}</span>
          <span className="min-w-0">
            <span className="block truncate text-sm leading-5 font-medium">{name}</span>
            <span className="block truncate leading-5 text-muted-foreground">{service?.address ?? detail}</span>
          </span>
        </div>
        {state && (
          <div className="flex items-start gap-2 text-muted-foreground">
            <StatusDot tone={state.tone} busy={state.tone === "live"} className="mt-1.5" />
            <div className="min-w-0 leading-5">
              {sentences(card).map((said) => (
                <div key={said.text} aria-hidden={!said.href || undefined} className="truncate">
                  <Said {...said} scroll={false} prefetch={false} draggable={false} className="nodrag nopan relative" />
                </div>
              ))}
            </div>
          </div>
        )}
        <button
          type="button" aria-label={`Actions for ${name}`} aria-haspopup="menu"
          className="nodrag nopan absolute top-2 right-2 size-8 cursor-pointer rounded-md text-muted-foreground hover:bg-accent"
          onClick={(event) => {
            const box = event.currentTarget.getBoundingClientRect()
            menu(id, box.left, box.bottom + 4)
          }}
        >
          <span aria-hidden>•••</span>
        </button>
      </div>
      {strips(card.data).map((name, i, all) => (
        <div
          key={i} aria-hidden
          className={cn("mx-3 flex h-8 items-center gap-2 border-x border-b border-border bg-muted px-2.5 text-muted-foreground", i === all.length - 1 && "rounded-b-xl")}
        >
          <HardDrive className="size-3.5 shrink-0" /><span className="truncate">{name}</span>
        </div>
      ))}
    </div>
  )
})
