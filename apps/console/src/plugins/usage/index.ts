import type { Screens } from "../registry"
import { CreditsScreen } from "./credits-screen"
import { PlansScreen } from "./plans-screen"
import { UsagePage } from "./usage-page"

export const screens: Screens = {
  menu: {
    "usage.usage": UsagePage,
  },
  admin_sections: {
    "usage.plans": PlansScreen,
    "usage.ai-credits": CreditsScreen,
  },
}
