"use client"

import * as Menu from "@radix-ui/react-dropdown-menu"
import type { ComponentProps } from "react"

import { cn } from "@/lib/cn"

export const DropdownMenu = Menu.Root
export const DropdownMenuTrigger = Menu.Trigger

export function DropdownMenuContent({ className, sideOffset = 6, ...props }: ComponentProps<typeof Menu.Content>) {
  return (
    <Menu.Portal>
      <Menu.Content
        sideOffset={sideOffset}
        collisionPadding={12}
        className={cn(
          "z-50 w-[270px] rounded-2xl border border-border bg-popover p-1.5 text-popover-foreground shadow-lg",
          "max-h-(--radix-dropdown-menu-content-available-height) overflow-y-auto",
          // Out of its button.
          "pop-in-out origin-(--radix-dropdown-menu-content-transform-origin) data-[side=bottom]:slide-in-from-top-1 data-[side=top]:slide-in-from-bottom-1",
          className,
        )}
        {...props}
      />
    </Menu.Portal>
  )
}

export function DropdownMenuItem({ className, ...props }: ComponentProps<typeof Menu.Item>) {
  return (
    <Menu.Item
      className={cn(
        "block cursor-pointer rounded-md px-2.5 py-2 outline-none select-none data-disabled:cursor-default data-disabled:text-muted-foreground data-highlighted:bg-accent",
        className,
      )}
      {...props}
    />
  )
}

export function DropdownMenuLabel({ className, ...props }: ComponentProps<typeof Menu.Label>) {
  return <Menu.Label className={cn("px-2.5 py-2 text-[13px] text-muted-foreground", className)} {...props} />
}

export function DropdownMenuSeparator() {
  return <Menu.Separator className="mx-1 my-1.5 h-px bg-border" />
}
