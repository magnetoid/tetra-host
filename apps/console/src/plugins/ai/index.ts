import type { Screens } from "../registry"
import { AiSection } from "./ai-section"
import { NewAiKey } from "./new-ai-key"
import { TeamAiKeys } from "./team-ai-keys"

export const screens: Screens = {
  project_settings: {
    "ai.ai-access": AiSection,
  },
  team_settings: {
    "ai.ai-access": TeamAiKeys,
  },
  new_items: {
    "ai.ai-access": NewAiKey,
  },
}
