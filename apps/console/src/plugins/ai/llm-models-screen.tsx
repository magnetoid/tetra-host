import { Sparkles } from "lucide-react"

import { PageHeader } from "@/components/shell/page-header"
import { Empty } from "@/components/ui/empty"
import type { LlmModels } from "@/contract/llm-models"
import { api } from "@/lib/api-server"

import { ModelList } from "./model-list"
import { SourceKey } from "./source-key"

/** The AI models that apps here can use. A platform admin chooses them, from all there are. */
export async function LlmModelsScreen() {
  const { manages, source, models } = await api<LlmModels>("/console/llm-models")
  return (
    <>
      <PageHeader title="LLM models" />
      <div className="grid grid-cols-[minmax(0,1fr)] gap-6">
        {manages && <SourceKey key={`${source?.ends_in}${source?.from_server}`} source={source} />}
        {models.length > 0 ? (
          <ModelList models={models} manages={manages} />
        ) : !manages && (
          <Empty icon={Sparkles} title="No models yet">The models you can use are listed here once a platform admin switches them on.</Empty>
        )}
      </div>
    </>
  )
}
