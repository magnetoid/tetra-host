import { Shield } from "lucide-react"

import type { Screens } from "../registry"
import { AttacksCard } from "./attacks-card"
import { AttacksTab } from "./attacks-tab"
import { projectNumbers } from "./project-numbers"
import { WatchScreen } from "./watch-screen"

export const icons = { "crowdsec.security": Shield }

export const screens: Screens = {
  security_tabs: {
    "crowdsec.attacks": AttacksTab,
  },
  security_cards: {
    "crowdsec.attacks": AttacksCard,
  },
  project_numbers: {
    "crowdsec.attacks": projectNumbers,
  },
  admin_sections: {
    "crowdsec.security": WatchScreen,
  },
}
