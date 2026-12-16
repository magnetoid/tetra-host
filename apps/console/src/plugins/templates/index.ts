import { later } from "@/components/shell/later"

import type { Screens } from "../registry"

export const screens: Screens = {
  new_items: {
    "templates.template": later("App from a template", "Start with WordPress, Ghost or another ready-made app.", "/apps"),
  },
}
