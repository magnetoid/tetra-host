"use client"

import "@xyflow/react/dist/base.css"

import {
  Background, BackgroundVariant, MarkerType, Position, ReactFlow, ReactFlowProvider, useReactFlow, useViewportStore,
} from "@xyflow/react"
import { useCallback, useEffect, useMemo, useRef, useState, type CSSProperties, type KeyboardEvent } from "react"

import type { PluginCards } from "@/components/project/service-group"
import type { CardPlace, ProjectMapData } from "@/contract/map"
import type { Item } from "@/contract/plugins"
import { motionOff } from "@/lib/motion"
import { projectLink } from "@/lib/project-link"

import { freeSpot, GRID, inSight, nearest, place, WIDTH, type Box, type Point } from "./map-arrange"
import { Arrow, type ArrowEdge } from "./map-arrow"
import { CardOnMap, heightOf, MapDoings, spoken, type CardNode, type MapCard } from "./map-card"
import { CardMenu, GroundMenu } from "./map-menu"
import { keepSpot, takeSpot } from "./map-spot"
import { FIT, MapTools } from "./map-tools"
import { usePlaces } from "./use-places"

export type MapProps = {
  project: string
  env: string
  /** Apps and databases. */
  cards: MapCard[]
  /** What plugins add, each read on its own. Null for what can't be read. In the same order each time. */
  pluginCards: Promise<PluginCards | null>[]
  arrows: ProjectMapData["arrows"]
  /** Null when they, and the arrows, can't be read just now. */
  places: CardPlace[] | null
  /** The card whose pages are open beside the map. */
  open: string | null
  /** Whether this person may move cards. */
  canArrange: boolean
  /** Whether this person may start, stop and remove services. */
  canChange: boolean
  newItems: Item[]
}

const NODES = { card: CardOnMap }
const EDGES = { arrow: Arrow }
const WAYS = { ArrowLeft: "left", ArrowRight: "right", ArrowUp: "up", ArrowDown: "down" } as const
const STEPS: Record<string, Point> = {
  ArrowLeft: { x: -GRID, y: 0 }, ArrowRight: { x: GRID, y: 0 }, ArrowUp: { x: 0, y: -GRID }, ArrowDown: { x: 0, y: GRID },
}
const LOOK = {
  "--xy-background-color": "var(--background)", "--xy-background-pattern-color": "var(--past-quiet)",
  "--xy-attribution-background-color": "transparent",
} as CSSProperties

type OpenMenu = { card: string | null; at: Point; open: boolean }

export default function MapCanvas(props: MapProps) {
  return <ReactFlowProvider><Canvas {...props} /></ReactFlowProvider>
}

function Canvas({ project, env, cards: services, pluginCards, arrows: newArrows, places, open, canArrange: mayArrange, canChange, newItems }: MapProps) {
  const here = `${project}/${env}`
  const { saved, known, save, tidy } = usePlaces(
    `/console/projects/${encodeURIComponent(project)}/map/places?${new URLSearchParams({ env })}`, places,
  )
  const canArrange = mayArrange && known
  // Without them the cards that nobody moved would jump, so the last ones stay.
  const [arrows, setArrows] = useState(newArrows)
  if (places && arrows !== newArrows) setArrows(newArrows)
  const added = useAdded(pluginCards)
  const cards = useMemo(() => [...services, ...added], [services, added])
  const byId = useMemo(() => new Map(cards.map((c) => [c.id, c])), [cards])
  const boxes = useMemo(() => place(cards.map((c) => ({ id: c.id, height: heightOf(c) })), arrows, saved), [cards, arrows, saved])

  const [moving, setMoving] = useState<string | null>(null)
  const [pointed, setPointed] = useState<string | null>(null)
  const [arrowsShown, setArrowsShown] = useState(true)
  const [menu, setMenu] = useState<OpenMenu | null>(null)

  const wanted = useMemo(() => boxes.map((box): CardNode => {
    const card = byId.get(box.id)!
    const uses = arrows.filter((a) => a.source === card.id).flatMap((a) => byId.get(a.target)?.name ?? [])
    return {
      id: box.id, type: "card", position: { x: box.x, y: box.y }, width: box.width, height: box.height, measured: { width: box.width, height: box.height }, handles: handlesOf(box),
      data: { card, label: spoken(card, uses), open: card.id === open, moving: card.id === moving },
    }
  }), [boxes, byId, arrows, open, moving])
  const [nodes, setNodes] = useState(wanted)
  const [from, setFrom] = useState(wanted)
  if (from !== wanted) {
    setFrom(wanted)
    // A card that is on its way stays in the hand.
    const held = new Map(nodes.filter((n) => n.dragging).map((n) => [n.id, n.position]))
    setNodes(wanted.map((n) => (held.has(n.id) ? { ...n, position: held.get(n.id)!, dragging: true } : n)))
  }

  const edges = useMemo(() => (arrowsShown ? arrows : []).filter((a) => byId.has(a.source) && byId.has(a.target)).map((a): ArrowEdge => {
    const now = pointed === a.source || pointed === a.target
    return {
      id: `${a.source} ${a.target}`, source: a.source, target: a.target, type: "arrow", data: { variables: a.variables, pointed: now },
      markerEnd: { type: MarkerType.ArrowClosed, color: now ? "var(--primary)" : "var(--past)", width: 18, height: 18 },
    }
  }), [arrows, arrowsShown, byId, pointed])

  /** Keeps where a card was put, and where the ones without a place are shown, so that they don't jump. */
  const put = useCallback((moved: CardPlace[]) => {
    const ids = new Set(moved.map((m) => m.card))
    save(moved, boxes.filter((b) => !saved.has(b.id) && !ids.has(b.id)).map((b) => ({ card: b.id, x: b.x, y: b.y })))
  }, [boxes, save, saved])

  const frame = useRef<HTMLDivElement>(null)
  const focus = (id: string) =>
    frame.current?.querySelector<HTMLElement>(`[data-card="${CSS.escape(id)}"]`)?.focus({ preventScroll: true })

  // The view: everything at first, later whatever people chose, moved only to keep a card in sight.
  const flow = useReactFlow()
  const [width, height] = [useViewportStore((s) => s.width), useViewportStore((s) => s.height)]
  const touched = useRef(false)
  const reveal = useCallback((id: string) => {
    const node = flow.getNode(id)
    if (!node || !width) return
    const box: Box = { id, ...node.position, width: WIDTH, height: node.height ?? 0 }
    const view = inSight(box, flow.getViewport(), { width, height })
    if (view) void flow.setViewport(view, { duration: motionOff() ? 0 : 200 })
  }, [flow, width, height])
  const ready = width > 0
  useEffect(() => {
    if (ready && !touched.current) void flow.fitView(FIT)
  }, [cards.length, flow, ready])
  useEffect(() => {
    if (open) reveal(open)
  }, [open, reveal])

  // Once the panel is closed, the keyboard is back on its card.
  const last = useRef(open)
  useEffect(() => {
    if (last.current && !open && (document.activeElement ?? document.body) === document.body) focus(last.current)
    last.current = open
  }, [open])

  // A service that was added from the ground's menu goes where that menu was.
  useEffect(() => {
    if (!canArrange) return
    const found = takeSpot(here, services.map((c) => c.id))
    const card = found && byId.get(found.card)
    if (!card) return
    const point = freeSpot(boxes.filter((b) => b.id !== card.id), heightOf(card), found.point)
    put([{ card: card.id, ...point }])
  }, [here, services, byId, boxes, canArrange, put])

  function endMove() {
    const node = nodes.find((n) => n.id === moving)
    setMoving(null)
    if (!node?.dragging) return
    setNodes((now) => now.map((n) => (n.id === node.id ? { ...n, dragging: false } : n)))
    put([placeOf(node)])
  }

  function putBack() {
    setMoving(null)
    setNodes((now) => now.map((n) => (n.id === moving ? wanted.find((w) => w.id === n.id) ?? n : n)))
  }

  function press(event: KeyboardEvent) {
    const id = (event.target as HTMLElement).dataset?.card
    if (!id) return
    const step = STEPS[event.key]
    if (id === moving) {
      if (step) setNodes((now) => now.map((n) => (n.id === id ? { ...n, dragging: true, position: { x: n.position.x + step.x, y: n.position.y + step.y } } : n)))
      else if (event.key === "Enter") endMove()
      else if (event.key === "Escape") putBack()
      else return
      event.stopPropagation()
    } else if (step) {
      const at = boxes.find((b) => b.id === id)
      const next = at && nearest(at, boxes, WAYS[event.key as keyof typeof WAYS])
      if (next) focus(next.id)
    } else return
    event.preventDefault()
  }

  const doings = useMemo(() => ({
    menu: (id: string, x: number, y: number) => setMenu({ card: id, at: { x, y }, open: true }),
    point: setPointed,
  }), [])
  const opened = menu?.card ? byId.get(menu.card) : undefined
  const forMenu = menu && { at: menu.at, open: menu.open, onClose: () => setMenu({ ...menu, open: false }) }

  return (
    <MapDoings value={doings}>
      <div
        ref={frame} className="relative h-full min-w-0 flex-1" onKeyDown={press}
        onFocus={(event) => {
          const id = (event.target as HTMLElement).dataset?.card
          if (id && event.target.matches(":focus-visible")) reveal(id)
        }}
        onBlur={(event) => {
          if (moving && (event.target as HTMLElement).dataset?.card === moving) endMove()
        }}
      >
        <ReactFlow
          nodes={nodes} edges={edges} nodeTypes={NODES} edgeTypes={EDGES} style={LOOK}
          onNodesChange={(changes) => setNodes((now) => changes.applyTo(now))}
          onNodeDragStart={() => { touched.current = true }}
          onNodeDragStop={(_, node) => put([placeOf(node)])}
          onMoveStart={(event) => { if (event) touched.current = true }}
          onPaneContextMenu={(event) => {
            event.preventDefault()
            if (canArrange) setMenu({ card: null, at: { x: event.clientX, y: event.clientY }, open: true })
          }}
          nodesDraggable={canArrange} nodeDragThreshold={4} snapToGrid snapGrid={[GRID, GRID]}
          nodesConnectable={false} nodesFocusable={false} edgesFocusable={false} elementsSelectable={false}
          disableKeyboardA11y deleteKeyCode={null} selectionKeyCode={null} multiSelectionKeyCode={null}
          minZoom={0.2} maxZoom={1.5} zoomOnDoubleClick={false}
        >
          <Background variant={BackgroundVariant.Dots} gap={GRID} size={1.5} />
          <MapTools arrows={arrowsShown} onArrows={() => setArrowsShown((now) => !now)} onTidy={canArrange ? tidy : null} />
        </ReactFlow>
        <p role="status" className="sr-only">
          {moving && `Moving ${byId.get(moving)?.name}. Use the arrow keys, then Enter. Escape puts it back.`}
        </p>
      </div>
      {forMenu && opened && (
        <CardMenu
          key={opened.id} {...forMenu} card={opened} project={project} env={env} canChange={canChange}
          leadsTo={opened.id === open ? projectLink(project, "overview", { env, view: "map" }) : undefined}
          onMove={canArrange ? () => setMoving(opened.id) : null} onLeft={() => focus(opened.id)}
        />
      )}
      {forMenu && !menu.card && (
        <GroundMenu
          {...forMenu} project={project} env={env} newItems={newItems} onTidy={tidy} onLeft={() => {}}
          onPick={() => keepSpot(here, flow.screenToFlowPosition(menu.at), services.map((c) => c.id))}
        />
      )}
    </MapDoings>
  )
}

/** Where arrows meet a card, told in advance, so that they are there with the first picture. */
const handlesOf = ({ width, height }: Box): CardNode["handles"] => [
  { type: "target", position: Position.Left, x: 0, y: height / 2, width: 1, height: 1 },
  { type: "source", position: Position.Right, x: width, y: height / 2, width: 1, height: 1 },
]

const placeOf = ({ id, position }: CardNode): CardPlace => ({ card: id, x: Math.round(position.x), y: Math.round(position.y) })

/** The cards of plugins as they come. The last ones stay until there are new ones. */
function useAdded(promises: Promise<PluginCards | null>[]): MapCard[] {
  const [read, setRead] = useState<ReadonlyMap<number, PluginCards>>(new Map())
  useEffect(() => {
    let wanted = true
    promises.forEach((promise, i) => void promise.then((cards) => {
      if (wanted && cards) setRead((now) => new Map(now).set(i, cards))
    }, () => {}))
    return () => {
      wanted = false
    }
  }, [promises])
  return useMemo(
    () => promises.flatMap((_, i) => read.get(i) ?? []).map(({ title, ...card }) => ({ ...card, what: title, data: [] })),
    [promises, read],
  )
}
