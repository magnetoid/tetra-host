import { later } from "@/components/shell/later"

import type { Screens } from "../registry"
import { StorageCard } from "./storage-card"

export const screens: Screens = {
  overview_cards: {
    "storage.storage": StorageCard,
  },
  new_items: {
    "storage.storage": later("File storage", "Add space for uploads and large files.", "/storage"),
  },
}
