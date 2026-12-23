"use client"

import { toast } from "sonner"

import { Avatar } from "@/components/ui/avatar"
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"
import type { Capabilities } from "@/contract/plugins"
import Link from "next/link"

import { signOut } from "@/lib/sign-out"
import { applyTheme, getTheme } from "@/lib/theme"

/** Who is signed in, and for which team. It sits in the top right corner: of the bar on a phone, of the page otherwise. */
export function AccountMenu({ person, team }: Pick<Capabilities, "person" | "team">) {
  return (
    <DropdownMenu>
      <DropdownMenuTrigger className="flex max-w-72 min-w-0 cursor-pointer items-center gap-2.5 rounded-md p-1.5 text-right leading-tight hover:bg-accent">
        {/* A phone's bar only has room for the initials. The open menu says the rest. */}
        <span className="min-w-0 max-wide:sr-only">
          <span className="block truncate text-[13px] text-muted-foreground">{team.name}</span>{" "}
          <span className="block truncate">{person.name}</span>
        </span>
        <Avatar name={person.name || person.email} photo={person.photo} />
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end">
        <DropdownMenuLabel>
          <span className="block truncate font-medium text-foreground">{person.name}</span>
          <span className="block truncate">{person.email}</span>
          <span className="block truncate wide:hidden">{team.name}</span>
        </DropdownMenuLabel>
        <ThemeItem />
        <DropdownMenuSeparator />
        <DropdownMenuItem asChild>
          <Link href="/account">Your profile</Link>
        </DropdownMenuItem>
        <DropdownMenuItem onSelect={() => signOut((reason) => toast.error(reason))}>Sign out</DropdownMenuItem>
      </DropdownMenuContent>
    </DropdownMenu>
  )
}

/** Its own component so that it reads the theme each time the menu opens. */
function ThemeItem() {
  const other = getTheme() === "dark" ? "light" : "dark"
  return <DropdownMenuItem onSelect={() => applyTheme(other)}>Use {other} colours</DropdownMenuItem>
}
