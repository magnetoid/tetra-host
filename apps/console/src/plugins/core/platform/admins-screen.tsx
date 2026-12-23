import { Avatar } from "@/components/ui/avatar"
import type { Staff } from "@/contract/platform"
import { api } from "@/lib/api-server"
import { getCapabilities } from "@/lib/capabilities"

/** To read only: the backend has no way to make or remove a platform admin. */
export async function AdminsScreen() {
  const [staff, { person }] = await Promise.all([api<Staff>("/admin"), getCapabilities()])
  // The answer holds everybody in the platform's own team.
  const people = staff.admins.filter((a) => a.role === "platform_admin" && a.is_active)
  return (
    <section>
      <h2 className="mb-1.5 text-base font-semibold">Admins</h2>
      <p className="mb-5 text-muted-foreground">People who can open Platform admin. They are set up on the server, not here.</p>
      <ul aria-label="Platform admins" className="max-w-[760px] divide-y divide-border border-y border-border">
        {people.map((a) => (
          <li key={a.id} className="flex items-center gap-4 py-3">
            <Avatar name={a.full_name || a.email} />
            <div className="min-w-0">
              <p className="truncate font-medium">{a.full_name || a.email}{a.email === person.email && " (you)"}</p>
              <p className="truncate text-[13px] text-muted-foreground">{a.email}</p>
            </div>
          </li>
        ))}
      </ul>
    </section>
  )
}
