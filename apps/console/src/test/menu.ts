import { screen } from "@testing-library/react"

/** What the open menu offers, by name. Some items also say what they do. */
export const offered = () =>
  screen.getAllByRole("menuitem").map((item) => {
    const label = item.getAttribute("aria-labelledby")
    return (label ? document.getElementById(label) : item)?.textContent
  })
