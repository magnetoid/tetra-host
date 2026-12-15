import type { Service } from "@/contract/projects"

/** Why an app that didn't come from Git has fewer screens. Nothing for one that did. */
export function OriginNote({ origin }: { origin: Service["origin"] }) {
  if (origin !== "imported" && origin !== "template") return null
  return (
    <p className="text-muted-foreground">
      {origin === "imported" ? "Imported from another server." : "Installed from a template."} Deploying from Git
      isn&apos;t available for this app.
    </p>
  )
}
