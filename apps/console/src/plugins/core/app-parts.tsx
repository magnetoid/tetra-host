import { ServiceRows } from "@/components/project/service-group"
import { wordFor } from "@/components/project/service-state"
import { Card } from "@/components/ui/card"
import type { AppDetail } from "@/contract/projects"

/** The containers an app is made of, when there is more than the app itself. */
export function AppParts({ parts, partsNote }: Pick<AppDetail, "parts" | "partsNote">) {
  if (parts.length < 2 && !partsNote) return null
  return (
    <Card aria-labelledby="parts" role="region">
      <h2 id="parts" className="mb-1.5 text-base font-semibold">Parts</h2>
      {partsNote ? <p className="text-muted-foreground">{partsNote}</p> : (
        <div className="-mb-2">
          <ServiceRows
            rows={parts.map(({ name, image, state }) => ({
              id: name, name, href: null, detail: image, state: { good: state === "running", label: wordFor(state) },
            }))}
          />
        </div>
      )}
    </Card>
  )
}
