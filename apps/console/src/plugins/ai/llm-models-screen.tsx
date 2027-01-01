import { Sparkles } from "lucide-react"

import { PageHeader } from "@/components/shell/page-header"
import { Alert } from "@/components/ui/alert"
import { Empty } from "@/components/ui/empty"
import type { AiAccount, LlmModels } from "@/contract/llm-models"
import { api } from "@/lib/api-server"
import { getCapabilities } from "@/lib/capabilities"

import { Accounts } from "./accounts"
import { ModelList } from "./model-list"
import { SourceKey } from "./source-key"

/** The AI models that apps here can use. A platform admin chooses them, from all there are. */
export async function LlmModelsScreen() {
  const { manages, usable, address, problem, source, models } = await api<LlmModels>("/console/llm-models")
  const [{ person }, accounts] = await Promise.all([
    getCapabilities(), manages && source ? api<AiAccount[]>("/admin/ai/accounts") : [],
  ])
  const on = models.some((model) => model.on)
  return (
    <>
      <PageHeader title="LLM models" />
      <div className="grid grid-cols-[minmax(0,1fr)] gap-6">
        {manages && <SourceKey key={`${source?.ends_in}${source?.from_server}`} source={source} />}
        {on && (
          <p className="max-w-[760px] text-muted-foreground">
            {usable ? (
              <>Apps ask them at <span className="font-mono wrap-anywhere">{address}</span>, in the form of OpenAI's API, with a key from their project's AI access.</>
            ) : manages ? "Your account can't ask them now. The server's settings have to allow changes at providers." : "Your account can't use them yet. Ask a platform admin to let it in."}
          </p>
        )}
        {models.length > 0 ? (
          <ModelList models={models} manages={manages} canTry={usable && person.role !== "member"} />
        ) : problem ? <Alert tone="error">{problem}</Alert> : !manages && (
          <Empty icon={Sparkles} title="No models yet">The models you can use are listed here once a platform admin switches them on.</Empty>
        )}
        {accounts.length > 0 && <Accounts initial={accounts} />}
      </div>
    </>
  )
}
