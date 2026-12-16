"use client"

import { toast } from "sonner"

import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"
import type { Capabilities } from "@/contract/plugins"
import { classicHref } from "@/lib/classic"
import { leaveFor } from "@/lib/leave-for"
import { applyTheme, getTheme } from "@/lib/theme"

export function AccountMenu({ person, team }: Pick<Capabilities, "person" | "team">) {
  const profile = classicHref("/account")
  return (
    <DropdownMenu>
      <DropdownMenuTrigger className="block min-w-0 cursor-pointer rounded-md px-2.5 py-[7px] text-left hover:bg-accent wide:w-full">
        <span className="block truncate text-[13px] text-muted-foreground">{team.name}</span>
        <span className="block truncate">{person.name}</span>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end">
        <DropdownMenuLabel className="truncate">{person.email}</DropdownMenuLabel>
        <ThemeItem />
        <DropdownMenuSeparator />
        {profile ? (
          <DropdownMenuItem asChild>
            <a href={profile}>Profile and security</a>
          </DropdownMenuItem>
        ) : (
          <DropdownMenuItem disabled>
            Profile <span className="text-[13px]">comes later</span>
          </DropdownMenuItem>
        )}
        <DropdownMenuItem onSelect={signOut}>Sign out</DropdownMenuItem>
      </DropdownMenuContent>
    </DropdownMenu>
  )
}

async function signOut() {
  const answer = await fetch("/api/session", { method: "DELETE" }).catch(() => null)
  if (answer?.ok) leaveFor("/auth/login")
  else toast.error("You're still signed in. The server didn't answer.")
}

/** Its own component so that it reads the theme each time the menu opens. */
function ThemeItem() {
  const other = getTheme() === "dark" ? "light" : "dark"
  return <DropdownMenuItem onSelect={() => applyTheme(other)}>Use {other} colours</DropdownMenuItem>
}
