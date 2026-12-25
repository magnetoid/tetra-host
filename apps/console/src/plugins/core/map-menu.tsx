"use client"

import Link from "next/link"
import type { ReactNode } from "react"
import { createPortal } from "react-dom"

import { useServiceActions } from "@/components/project/service-menu"
import { hasNewItems, NewMenuItems } from "@/components/shell/new-menu"
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from "@/components/ui/dropdown-menu"
import type { Item } from "@/contract/plugins"
import type { Service } from "@/contract/projects"

import type { MapCard } from "./map-card"

type At = { x: number; y: number }
type MenuProps = {
  at: At
  open: boolean
  onClose: () => void
  /** Where the keyboard goes on once the menu is gone. */
  onLeft: () => void
}

/** A menu that opens at a point of the window. */
function MenuAt({ at, open, onClose, onLeft, label, children }: MenuProps & { label: string; children: ReactNode }) {
  return (
    <DropdownMenu key={`${at.x} ${at.y}`} open={open} onOpenChange={(now) => !now && onClose()}>
      {/* On the body: inside a page that is moved by a transform, "fixed" doesn't count from the window. */}
      {createPortal(
        <DropdownMenuTrigger asChild>
          <span aria-hidden className="pointer-events-none fixed" style={{ left: at.x, top: at.y }} />
        </DropdownMenuTrigger>,
        document.body,
      )}
      <DropdownMenuContent
        align="start" sideOffset={2} className="w-[230px]" aria-label={label} aria-labelledby={undefined}
        onCloseAutoFocus={(event) => {
          event.preventDefault()
          onLeft()
        }}
      >
        {children}
      </DropdownMenuContent>
    </DropdownMenu>
  )
}

type CardMenuProps = MenuProps & { card: MapCard; onMove: (() => void) | null }

/** What can be done with a card. */
export function CardMenu({ project, env, canChange, leadsTo, ...menu }: CardMenuProps & {
  project: string
  env: string
  canChange: boolean
  /** The address to open once the service is removed, when its own pages are open. */
  leadsTo?: string
}) {
  const { service } = menu.card
  if (service && canChange) return <WithActions {...menu} project={project} env={env} service={service} leadsTo={leadsTo} />
  return <MenuOf {...menu} />
}

function WithActions({ project, env, service, leadsTo, ...menu }: CardMenuProps & { project: string; env: string; service: Service; leadsTo?: string }) {
  const { busy, deploy, run, remove, question } = useServiceActions(project, env, service, leadsTo)
  return (
    <>
      <MenuOf {...menu} last={<DropdownMenuItem onSelect={remove}>Remove</DropdownMenuItem>}>
        {deploy && <DropdownMenuItem disabled={busy} onSelect={deploy}>Deploy</DropdownMenuItem>}
        {run && service.state !== "stopped" && <DropdownMenuItem onSelect={() => run("restart")}>Restart</DropdownMenuItem>}
        {run && service.state !== "running" && <DropdownMenuItem onSelect={() => run("start")}>Start</DropdownMenuItem>}
        {run && service.state !== "stopped" && <DropdownMenuItem onSelect={() => run("stop")}>Stop</DropdownMenuItem>}
      </MenuOf>
      {question}
    </>
  )
}

function MenuOf({ card, onMove, children, last, ...menu }: CardMenuProps & { children?: ReactNode; last?: ReactNode }) {
  const address = card.service?.address
  return (
    <MenuAt {...menu} label={`Actions for ${card.name}`}>
      {card.href && <DropdownMenuItem asChild><Link href={card.href} scroll={false}>Open</Link></DropdownMenuItem>}
      {address && (
        <DropdownMenuItem asChild>
          <a href={`https://${address}`} target="_blank" rel="noreferrer">Visit<span className="sr-only"> (opens in a new tab)</span></a>
        </DropdownMenuItem>
      )}
      {card.logs && <DropdownMenuItem asChild><Link href={card.logs} scroll={false}>See logs</Link></DropdownMenuItem>}
      {children}
      {onMove && <DropdownMenuItem onSelect={onMove}>Move</DropdownMenuItem>}
      {last}
    </MenuAt>
  )
}

/** What can be done on the ground of the map. */
export function GroundMenu({ project, env, newItems, onPick, onTidy, ...menu }: MenuProps & {
  project: string
  env: string
  newItems: Item[]
  onPick: () => void
  onTidy: () => void
}) {
  return (
    <MenuAt {...menu} label="Map">
      {hasNewItems(newItems, project) && <NewMenuItems items={newItems} project={project} env={env} onPick={onPick} />}
      <DropdownMenuItem onSelect={onTidy}>Tidy up</DropdownMenuItem>
    </MenuAt>
  )
}
