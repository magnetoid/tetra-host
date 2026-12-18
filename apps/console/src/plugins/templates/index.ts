import type { Screens } from "../registry"
import { NewFromTemplate } from "./new-from-template"

export const screens: Screens = {
  new_items: {
    "templates.template": NewFromTemplate,
  },
}
