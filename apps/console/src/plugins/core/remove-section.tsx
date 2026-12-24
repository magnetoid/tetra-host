import { RemoveButton } from "@/components/project/remove-button"
import { getCapabilities } from "@/lib/capabilities"

import type { AppScreenProps } from "../registry"

export async function RemoveSection({ project, service }: AppScreenProps) {
  const { person } = await getCapabilities()
  const { slug, environment } = project
  const why = person.role === "member" ? "Only owners and admins can remove an app."
    : environment.kind === "preview" ? "A preview is removed when its branch is deleted, or together with its app."
      : null
  return (
    <section>
      <h2 className="mb-1.5 text-base font-semibold">Remove</h2>
      {why ? <p className="text-muted-foreground">{why}</p> : (
        <>
          <p className="mb-4 max-w-[640px] text-muted-foreground">
            {service.origin === "git"
              ? "The app is stopped and taken off the server. Its repository stays as it is."
              : "The app is stopped and taken off the server. You choose whether its data goes too."}
          </p>
          <RemoveButton project={slug} env={environment.slug} service={service} />
        </>
      )}
    </section>
  )
}
