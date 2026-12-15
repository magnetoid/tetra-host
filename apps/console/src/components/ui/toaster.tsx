"use client"

import { Toaster as Sonner } from "sonner"

/** Short confirmations. Anything a person must act on belongs on the page instead. */
export function Toaster() {
  return (
    <Sonner
      position="bottom-center"
      toastOptions={{
        style: {
          background: "var(--foreground)",
          color: "var(--background)",
          border: 0,
          fontFamily: "inherit",
          fontSize: "14px",
        },
        actionButtonStyle: { background: "transparent", color: "inherit", textDecoration: "underline" },
      }}
    />
  )
}
