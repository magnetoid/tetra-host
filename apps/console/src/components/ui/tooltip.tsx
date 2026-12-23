"use client"

import * as Primitive from "@radix-ui/react-tooltip"
import type { ComponentProps, ReactNode } from "react"

export const TooltipProvider = Primitive.Provider

/** A word about something that shows only an icon. Never the only place where something is said. */
export function Tooltip({ label, children, ...props }: { label: ReactNode; children: ReactNode } & Omit<ComponentProps<typeof Primitive.Content>, "children">) {
  return (
    <Primitive.Root>
      <Primitive.Trigger asChild>{children}</Primitive.Trigger>
      <Primitive.Portal>
        <Primitive.Content
          sideOffset={8}
          collisionPadding={8}
          className="z-50 animate-in rounded-md bg-foreground px-2.5 py-1.5 text-[13px] text-background duration-150 fade-in-0 zoom-in-95"
          {...props}
        >
          {label}
        </Primitive.Content>
      </Primitive.Portal>
    </Primitive.Root>
  )
}
