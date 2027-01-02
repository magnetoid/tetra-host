import { Shield } from "lucide-react"

import type { Screens } from "../registry"
import { SecurityPage } from "./security-page"
import { SecurityTab } from "./security-tab"

export const icons = { "security.security": Shield }

export const screens: Screens = {
  menu: {
    "security.security": SecurityPage,
  },
  project_tabs: {
    "security.security": SecurityTab,
  },
}
