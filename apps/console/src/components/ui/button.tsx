import { Slot } from "@radix-ui/react-slot"
import { cva, type VariantProps } from "class-variance-authority"
import type { ComponentProps } from "react"

import { cn } from "@/lib/cn"

/** A button gives a little when pressed. A link in a sentence doesn't. */
const PRESS = "not-disabled:active:scale-[0.97]"

const buttonVariants = cva(
  "inline-flex h-9 shrink-0 cursor-pointer items-center justify-center gap-2 rounded-md px-3 font-medium whitespace-nowrap transition-[color,background-color,border-color,scale] disabled:cursor-default disabled:opacity-50",
  {
    variants: {
      variant: {
        primary: `bg-primary text-primary-foreground hover:bg-[color-mix(in_oklab,var(--primary),black_12%)] ${PRESS}`,
        secondary: `border border-border bg-background hover:bg-accent ${PRESS}`,
        danger: `border border-border bg-background text-status-err hover:bg-status-err-soft ${PRESS}`,
        link: "h-auto px-0 font-normal text-link hover:underline",
      },
    },
    defaultVariants: { variant: "secondary" },
  },
)

type ButtonProps = ComponentProps<"button"> & VariantProps<typeof buttonVariants> & { asChild?: boolean }

export function Button({ variant, asChild, className, type, ...props }: ButtonProps) {
  const Comp = asChild ? Slot : "button"
  return (
    <Comp
      className={cn(buttonVariants({ variant }), className)}
      {...(asChild ? {} : { type: type ?? "button" })}
      {...props}
    />
  )
}
