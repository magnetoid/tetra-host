import { later } from "@/components/shell/later"

import type { Screens } from "../registry"

export const screens: Screens = {
  team_settings: {
    "addons.add-ons": later("Add-ons", "Cloudflare plans and other paid extras.", "/marketplace"),
  },
}
