"use client"

import { useEffect, useRef, useState } from "react"

import type { Deployment } from "@/contract/projects"
import { api } from "@/lib/api-client"
import { isNotFound } from "@/lib/errors"
import { isRunning } from "@/lib/format"

const READ_EVERY = 1000

export const deploymentPath = (project: string, id: string) =>
  `/console/projects/${encodeURIComponent(project)}/deployments/${encodeURIComponent(id)}`

/** One deployment, read every second until it is over. `known` is what the page has of it, if anything. */
export function useDeployment(project: string, id: string, known: Deployment | null, onOver?: () => void) {
  const [newer, setNewer] = useState<Deployment | null>(null)
  const [lost, setLost] = useState(false)
  const [gone, setGone] = useState(false)
  // Once the page itself knows how it ended, that is the newest there is.
  const deployment = newer && (!known || isRunning(known)) ? newer : known
  const running = !deployment || isRunning(deployment)
  const path = deploymentPath(project, id)
  const over = useRef(onOver)
  useEffect(() => {
    over.current = onOver
  })

  useEffect(() => {
    if (!running) return
    let stopped = false
    let timer: ReturnType<typeof setTimeout>
    const read = async () => {
      try {
        const next = await api<Deployment>(path)
        if (stopped) return
        setLost(false)
        setNewer(next)
        if (!isRunning(next)) return over.current?.()
      } catch (error) {
        if (stopped) return
        if (isNotFound(error)) return setGone(true)
        setLost(true)
      }
      timer = setTimeout(read, READ_EVERY)
    }
    timer = setTimeout(read, known ? READ_EVERY : 0)
    return () => {
      stopped = true
      clearTimeout(timer)
    }
    // What the page knows only says how soon to begin.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [running, path])

  return { deployment, running, lost: lost && running && !gone, gone, setNewer }
}
