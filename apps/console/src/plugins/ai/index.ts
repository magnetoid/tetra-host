import { later } from "@/components/shell/later"

import type { Screens } from "../registry"

export const screens: Screens = {
  project_settings: {
    "ai.ai-access": later("AI access", "The models this project can use and its monthly limit.", "/marketplace"),
  },
  new_items: {
    "ai.ai-access": later("AI model access", "Create a key with a spending limit.", "/marketplace"),
  },
}
