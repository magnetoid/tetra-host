import { Gauge, Layers, Sparkles } from "lucide-react"

import type { Screens } from "../registry"
import { CreditsScreen } from "./credits-screen"
import { PlansScreen } from "./plans-screen"
import { UsagePage } from "./usage-page"

export const icons = { "usage.usage": Gauge, "usage.plans": Layers, "usage.ai-credits": Sparkles }

export const screens: Screens = {
  menu: {
    "usage.usage": UsagePage,
  },
  admin_sections: {
    "usage.plans": PlansScreen,
    "usage.ai-credits": CreditsScreen,
  },
}
