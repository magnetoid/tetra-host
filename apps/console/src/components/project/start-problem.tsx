import Link from "next/link"

import { isUnanswered, reasonOf } from "@/lib/api-client"
import { projectLink } from "@/lib/project-link"

import type { Place } from "./place-picker"

/** Why a new service didn't start. Fetching its image can take longer than an answer may, and then it goes on. */
export function StartProblem({ error, place }: { error: unknown; place: Place | null }) {
  return (
    <p role="alert" className="wrap-anywhere text-status-err">
      {place && isUnanswered(error) ? (
        <>
          No answer came yet. It may still be starting. Look in{" "}
          <Link href={projectLink(place.project, "overview", { env: place.environment.slug })} className="text-link hover:underline">Overview</Link>
          {" "}before you try again.
        </>
      ) : reasonOf(error)}
    </p>
  )
}
