import type { Item, Place } from "@/contract/plugins"
import { cn } from "@/lib/cn"

export const PLACES: [Place, string][] = [
  ["menu", "Main menu"],
  ["project_tabs", "Project tabs"],
  ["overview_services", "Services of a project"],
  ["overview_cards", "Project overview"],
  ["project_settings", "Project settings"],
  ["app_tabs", "An app's page"],
  ["app_cards", "An app's overview"],
  ["use_cards", "What services use"],
  ["project_numbers", "Numbers on Projects"],
  ["app_settings", "An app's settings"],
  ["domain_tabs", "On a domain"],
  ["service_pages", "A service's page"],
  ["security_tabs", "Security page"],
  ["security_cards", "Security overview"],
  ["team_settings", "Settings"],
  ["new_items", "+ New"],
]

/** The whole panel at a glance, with what one plugin adds picked out. */
export function PanelMap({ items, plugin }: { items: Record<Place, Item[]>; plugin: string | null }) {
  return (
    <section aria-labelledby="panel-map" className="rounded-2xl border border-border p-[18px] wide:sticky wide:top-6">
      <h2 id="panel-map" className="text-base font-semibold">Your panel right now</h2>
      <p className="mt-1 text-[13px] text-muted-foreground">Point at a plugin to see what it adds.</p>
      {PLACES.filter(([place]) => items[place].length > 0).map(([place, name]) => (
        <div key={place}>
          <h3 className="mt-4 mb-1.5 text-[13px] text-muted-foreground">{name}</h3>
          <ul className="flex flex-wrap gap-[5px]">
            {items[place].map((item) => {
              const mine = plugin !== null && item.id.startsWith(`${plugin}.`)
              return (
                <li
                  key={item.id}
                  data-mine={mine || undefined}
                  className={cn("rounded-[5px] px-2 py-0.5 text-[13px]", mine ? "bg-primary text-primary-foreground" : "bg-muted")}
                >
                  {item.label}
                </li>
              )
            })}
          </ul>
        </div>
      ))}
    </section>
  )
}
