import { later } from "@/components/shell/later"

import type { Screens } from "../registry"

export const screens: Screens = {
  overview_cards: {
    "storage.storage": later("File storage", "Files this project keeps."),
  },
  new_items: {
    "storage.storage": later("File storage", "Add space for uploads and large files."),
  },
}
