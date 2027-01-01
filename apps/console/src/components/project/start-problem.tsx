import Link from "next/link"

import { Problem } from "@/components/ui/alert"
import { isUnanswered, reasonOf } from "@/lib/api-client"
import { projectLink } from "@/lib/project-link"

import type { Place } from "./place-picker"

/** Why a new service didn't start. Fetching its image can take longer than an answer may, and then it goes on. */
export function StartProblem({ error, place, newProject = false }: { error: unknown; place: Place | null; newProject?: boolean }) {
  return (
    <Problem>
      {newProject && isUnanswered(error) ? (
        <>
          No answer came yet. It may still be starting. Look in{" "}
          <Link href="/projects" className="text-link underline">Projects</Link>
          {" "}before you try again.
        </>
      ) : place && isUnanswered(error) ? (
        <>
          No answer came yet. It may still be starting. Look in{" "}
          <Link href={projectLink(place.project, "overview", { env: place.environment.slug })} className="text-link underline">Overview</Link>
          {" "}before you try again.
        </>
      ) : reasonOf(error)}
    </Problem>
  )
}
