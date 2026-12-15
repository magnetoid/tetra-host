"use client"

import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"
import type { Capabilities } from "@/contract/plugins"
import { applyTheme, getTheme } from "@/lib/theme"

export function AccountMenu({ person, team }: Pick<Capabilities, "person" | "team">) {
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
        <DropdownMenuItem disabled>
          Profile <span className="text-[13px]">comes later</span>
        </DropdownMenuItem>
        <DropdownMenuItem disabled>
          Sign out <span className="text-[13px]">comes later</span>
        </DropdownMenuItem>
      </DropdownMenuContent>
    </DropdownMenu>
  )
}

/** Its own component so that it reads the theme each time the menu opens. */
function ThemeItem() {
  const other = getTheme() === "dark" ? "light" : "dark"
  return <DropdownMenuItem onSelect={() => applyTheme(other)}>Use {other} colours</DropdownMenuItem>
}
