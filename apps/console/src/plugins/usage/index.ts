import type { Screens } from "../registry"
import { PlansScreen } from "./plans-screen"
import { UsagePage } from "./usage-page"

export const screens: Screens = {
  menu: {
    "usage.usage": UsagePage,
  },
  admin_sections: {
    "usage.plans": PlansScreen,
  },
}
