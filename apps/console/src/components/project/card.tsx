import { unstable_rethrow } from "next/navigation"
import type { ReactNode } from "react"

import type { ProjectDetail } from "@/contract/projects"
import { api } from "@/lib/api-server"
import { Card as Frame } from "@/components/ui/card"
import { Loading, Skeleton } from "@/components/ui/skeleton"
import { NotBuiltError } from "@/lib/errors"

/** One plugin's card on Overview. When its data can't be read, only this card says so. */
export async function Card<T>({
  title,
  project,
  segment,
  app,
  children,
}: {
  title: string
  project: ProjectDetail
  segment: string
  /** For a card about one app. */
  app?: string
  children: (data: T) => ReactNode
}) {
  let body: ReactNode
  try {
    const env = project.environment?.slug
    const query = new URLSearchParams({ ...(env && env !== "production" && { env }), ...(app && { app }) }).toString()
    body = children(await api<T>(`/console/projects/${encodeURIComponent(project.slug)}/cards/${segment}${query && `?${query}`}`))
  } catch (error) {
    unstable_rethrow(error)
    if (error instanceof NotBuiltError) return null
    console.error(error)
    body = <p className="text-muted-foreground">{title} couldn't be loaded.</p>
  }
  return (
    <Frame>
      <h3 className="mb-1.5 text-base font-semibold">{title}</h3>
      {body}
    </Frame>
  )
}

export function CardLoading({ title }: { title: string }) {
  return (
    <Frame>
      <h3 className="mb-1.5 text-base font-semibold">{title}</h3>
      <Loading><Skeleton className="w-3/5" /><Skeleton className="w-2/5" /></Loading>
    </Frame>
  )
}
