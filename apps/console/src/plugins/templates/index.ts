import { Store } from "lucide-react"

import type { Screens } from "../registry"
import { Marketplace } from "./marketplace"
import { NewFromMarketplace } from "./new-from-marketplace"

export const icons = { "templates.marketplace": Store }

export const screens: Screens = {
  menu: {
    "templates.marketplace": Marketplace,
  },
  new_items: {
    "templates.template": NewFromMarketplace,
  },
}
