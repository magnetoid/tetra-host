import { screen } from "@testing-library/react"

/** What the open menu offers, by name. Some items also say what they do, which isn't a part of that. */
export const offered = () =>
  screen.getAllByRole("menuitem").map((item) => {
    const name = item.cloneNode(true) as HTMLElement
    for (const more of name.querySelectorAll("[aria-hidden]")) more.remove()
    return name.textContent
  })
