"use client"

import { useCallback, useEffect, useMemo, useRef, useState } from "react"
import { toast } from "sonner"

import type { CardPlace } from "@/contract/map"
import { api, reasonOf } from "@/lib/api-client"

import type { Point } from "./map-arrange"

const SAVE_AFTER = 500

/** A place that this browser chose. `answers` counts what came from the server since it was kept there. */
type Chosen = Point & { kept: boolean; answers: number }
type State = {
  /** The last answer of the server. */
  given: CardPlace[]
  chosen: Map<string, Chosen>
  /** The places were just forgotten. An answer from before that is passed over. */
  forgotten: boolean
}

const samePoint = (a: Point | undefined, b: Point) => a?.x === b.x && a.y === b.y

/**
 * A new answer of the server. It may have been asked for before the last change was kept, so a chosen place gives way
 * only to the second answer after that, or to one that says the same.
 */
function receive({ chosen, forgotten }: State, given: CardPlace[]): State {
  const places = new Map(given.map((p) => [p.card, p]))
  return {
    given,
    forgotten: false,
    chosen: new Map([...chosen].flatMap(([card, c]) => {
      if (!c.kept) return [[card, c]]
      if (c.answers > 0 || (!forgotten && samePoint(places.get(card), c))) return []
      return [[card, { ...c, answers: c.answers + 1 }]]
    })),
    ...(forgotten && given.length > 0 && { given: [] }),
  }
}

/** Where people put the cards. `path` is the address that keeps them. */
export function usePlaces(path: string, given: CardPlace[]) {
  const [state, setState] = useState<State>({ given, chosen: new Map(), forgotten: false })
  const [seen, setSeen] = useState(given)
  if (seen !== given) {
    setSeen(given)
    setState(receive(state, given))
  }

  const waiting = useRef({ moved: new Map<string, CardPlace>(), others: new Map<string, CardPlace>() })
  const timer = useRef<ReturnType<typeof setTimeout>>(undefined)
  // One change at a time, or an older one could land last.
  const queue = useRef<Promise<unknown>>(Promise.resolve())

  const send = useCallback(() => {
    clearTimeout(timer.current)
    const { moved, others } = waiting.current
    if (moved.size === 0) return
    waiting.current = { moved: new Map(), others: new Map() }
    const sent = [...others.values(), ...moved.values()]
    const mark = (change: (chosen: Map<string, Chosen>, card: string, now: Chosen) => void) =>
      setState((state) => {
        const chosen = new Map(state.chosen)
        for (const place of sent) {
          const now = chosen.get(place.card)
          // It may have been moved again meanwhile.
          if (now && samePoint(now, place)) change(chosen, place.card, now)
        }
        return { ...state, chosen }
      })
    queue.current = queue.current.then(async () => {
      try {
        await api(path, { method: "PUT", body: { places: [...moved.values()], others: [...others.values()] } })
        mark((chosen, card, now) => chosen.set(card, { ...now, kept: true, answers: 0 }))
      } catch (error) {
        mark((chosen, card) => chosen.delete(card))
        toast.error(reasonOf(error))
      }
    })
  }, [path])

  useEffect(() => {
    window.addEventListener("pagehide", send)
    return () => {
      window.removeEventListener("pagehide", send)
      send()
    }
  }, [send])

  /** `others` are the cards without a place, where they are shown now, so that they stay there. */
  const save = useCallback((moved: CardPlace[], others: CardPlace[]) => {
    setState((state) => {
      const chosen = new Map(state.chosen)
      for (const { card, x, y } of [...others, ...moved]) chosen.set(card, { x, y, kept: false, answers: 0 })
      return { ...state, forgotten: false, chosen }
    })
    for (const place of others) if (!waiting.current.moved.has(place.card)) waiting.current.others.set(place.card, place)
    for (const place of moved) {
      waiting.current.others.delete(place.card)
      waiting.current.moved.set(place.card, place)
    }
    clearTimeout(timer.current)
    timer.current = setTimeout(send, SAVE_AFTER)
  }, [send])

  const saved = useMemo(() => new Map<string, Point>([
    ...state.given.map((p): [string, Point] => [p.card, { x: p.x, y: p.y }]),
    ...[...state.chosen].map(([card, { x, y }]): [string, Point] => [card, { x, y }]),
  ]), [state])

  /** The map arranges itself again, for everybody in the team. */
  function tidy() {
    const before = [...saved].map(([card, at]) => ({ card, ...at }))
    clearTimeout(timer.current)
    waiting.current = { moved: new Map(), others: new Map() }
    queue.current = queue.current.then(async () => {
      try {
        await api(path, { method: "DELETE" })
        setState({ given: [], chosen: new Map(), forgotten: true })
        toast("The map is tidied up for everybody.", before.length > 0 ? { action: { label: "Undo", onClick: () => save(before, []) } } : undefined)
      } catch (error) {
        toast.error(reasonOf(error))
      }
    })
  }

  return { saved, save, tidy }
}
