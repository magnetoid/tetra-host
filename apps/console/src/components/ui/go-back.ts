import { useRef } from "react"

/**
 * What to go back to. A menu's item is gone by then, so its menu's button stands in for it. A menu without a button
 * names something else on the page instead, by its id in `data-opener`.
 */
function openerOf(element: Element | null): HTMLElement | null {
  const menu = element?.closest<HTMLElement>("[role=menu]")
  const opener = menu?.getAttribute("aria-labelledby") ?? menu?.dataset.opener
  return opener ? document.getElementById(opener) : (element as HTMLElement | null)
}

/** For a dialog without a trigger of Radix's own, which would leave the keyboard nowhere when it closes. */
export function useGoBack() {
  const opener = useRef<HTMLElement | null>(null)
  return {
    onOpenAutoFocus: () => { opener.current = openerOf(document.activeElement) },
    onCloseAutoFocus: (event: Event) => {
      event.preventDefault()
      opener.current?.focus()
      if (document.activeElement === document.body || document.activeElement === null) {
        document.getElementById("content")?.focus({ preventScroll: true })
      }
    },
  }
}
