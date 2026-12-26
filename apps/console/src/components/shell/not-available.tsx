import Link from "next/link"

import { Button } from "@/components/ui/button"
import { canManagePlugins, type Role } from "@/contract/plugins"

/** Says what is missing and offers the way back. */
export function NotAvailable({ what, back }: { what: string; back: { href: string; label: string } }) {
  return (
    <section className="max-w-[560px] py-6">
      <title>Not available | Tetra</title>
      <h1 className="mb-4 text-base font-medium">{what}</h1>
      <Button asChild>
        <Link href={back.href}>{back.label}</Link>
      </Button>
    </section>
  )
}

export function PlatformAdminsOnly() {
  return (
    <NotAvailable what="Only platform admins can open this page." back={{ href: "/projects", label: "Go to Projects" }} />
  )
}

/** For an address that no switched-on plugin answers. */
export function SwitchedOff({ role }: { role: Role }) {
  if (!canManagePlugins(role)) {
    return <NotAvailable what="This page isn't available." back={{ href: "/projects", label: "Go to Projects" }} />
  }
  return (
    <NotAvailable
      what="This page isn't available. Its plugin may be switched off."
      back={{ href: "/settings/plugins", label: "Go to Plugins" }}
    />
  )
}
