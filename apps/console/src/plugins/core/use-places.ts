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

/**
 * Where people put the cards. `path` is the address that keeps them. `given` is null when they couldn't be read: the last
 * ones stay, and before any are known nothing may be moved.
 */
export function usePlaces(path: string, given: CardPlace[] | null) {
  const [state, setState] = useState<State>({ given: given ?? [], chosen: new Map(), forgotten: false })
  const [known, setKnown] = useState(given !== null)
  const [seen, setSeen] = useState(given)
  if (seen !== given) {
    setSeen(given)
    if (given) {
      setKnown(true)
      setState(receive(state, given))
    }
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
    const mark = (kept: boolean) =>
      setState((state) => {
        const chosen = new Map(state.chosen)
        const given = new Map(state.given.map((p) => [p.card, p]))
        for (const place of sent) {
          // A later move that fails comes back to here.
          if (kept) given.set(place.card, place)
          const now = chosen.get(place.card)
          // It may have been moved again meanwhile.
          if (!now || !samePoint(now, place)) continue
          if (kept) chosen.set(place.card, { ...now, kept, answers: 0 })
          else chosen.delete(place.card)
        }
        return { ...state, given: [...given.values()], chosen }
      })
    queue.current = queue.current.then(async () => {
      try {
        await api(path, { method: "PUT", keepalive: true, body: { places: [...moved.values()], others: [...others.values()] } })
        mark(true)
      } catch (error) {
        mark(false)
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
    const asked = saved
    const before = [...saved].map(([card, at]) => ({ card, ...at }))
    clearTimeout(timer.current)
    waiting.current = { moved: new Map(), others: new Map() }
    queue.current = queue.current.then(async () => {
      try {
        await api(path, { method: "DELETE" })
        // What was moved since stays.
        setState((now) => ({
          given: [], forgotten: true, chosen: new Map([...now.chosen].filter(([card, at]) => !samePoint(asked.get(card), at))),
        }))
        toast("The map is tidied up for everybody.", before.length > 0 ? { action: { label: "Undo", onClick: () => save(before, []) } } : undefined)
      } catch (error) {
        toast.error(reasonOf(error))
      }
    })
  }

  return { saved, known, save, tidy }
}
