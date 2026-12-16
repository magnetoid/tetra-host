import { laterPage } from "@/components/shell/later"

import type { Screens } from "../registry"

export const screens: Screens = {
  menu: {
    "usage.usage": laterPage("Usage", "What you use", "Traffic, build time and storage against your plan.", "/usage"),
  },
}
