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

/**
 * One that is off is `disabled`, and the keyboard passes it by. With `aria-disabled` alone it can still be reached, to
 * hear why it is off, and its `onSelect` has to do nothing.
 */
export function DropdownMenuItem({ className, ...props }: ComponentProps<typeof Menu.Item>) {
  return (
    <Menu.Item
      className={cn(
        "block cursor-pointer rounded-md px-2.5 py-2 outline-none select-none data-highlighted:bg-accent",
        "aria-disabled:cursor-default aria-disabled:text-muted-foreground",
        // Under the pointer it doesn't look like one that can be pressed. The keyboard still shows where it is.
        "aria-disabled:data-highlighted:bg-transparent aria-disabled:focus-visible:-outline-offset-2 aria-disabled:focus-visible:outline-solid",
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
