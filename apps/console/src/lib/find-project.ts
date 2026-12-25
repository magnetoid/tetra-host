import type { ProjectDetail } from "@/contract/projects"

import { api } from "./api-server"
import { isNotFound } from "./errors"

const read = (slug: string, env?: string) =>
  api<ProjectDetail>(`/console/projects/${encodeURIComponent(slug)}${env ? `?env=${encodeURIComponent(env)}` : ""}`)

type Found = ProjectDetail | { missing: "project" | "environment"; reason: string }

/** The project in one environment, or which of the two is missing. */
export async function findProject(slug: string, env?: string): Promise<Found> {
  try {
    return await read(slug, env)
  } catch (error) {
    if (!isNotFound(error)) throw error
    const projectExists = env !== undefined && (await read(slug).then(() => true, () => false))
    return projectExists
      ? { missing: "environment", reason: error.message }
      : { missing: "project", reason: "Project not found." }
  }
}
