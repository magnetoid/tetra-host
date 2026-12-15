import { later } from "@/components/shell/later"

import type { Screens } from "../registry"

export const screens: Screens = {
  overview_cards: {
    "errors.errors": later("Errors", "New errors since the last deployment."),
  },
}
