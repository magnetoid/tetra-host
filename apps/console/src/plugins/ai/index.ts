import { Sparkles } from "lucide-react"

import type { Screens } from "../registry"
import { AiSection } from "./ai-section"
import { LlmModelsScreen } from "./llm-models-screen"
import { NewAiKey } from "./new-ai-key"
import { TeamAiKeys } from "./team-ai-keys"

export const icons = { "ai.llm-models": Sparkles }

export const screens: Screens = {
  menu: {
    "ai.llm-models": LlmModelsScreen,
  },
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
