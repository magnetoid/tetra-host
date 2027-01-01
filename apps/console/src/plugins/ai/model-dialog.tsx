"use client"

import { Badge } from "@/components/ui/badge"
import { CopyButton } from "@/components/ui/copy-button"
import { Dialog } from "@/components/ui/dialog"
import type { LlmModel } from "@/contract/llm-models"

import { abilities, priceOf, tokens } from "./model-words"
import { TryModel } from "./try-model"

/** One model in a window over the list. */
export function ModelDialog({ model, on, manages, canTry, onClose }: {
  model: LlmModel | null; on: boolean; manages: boolean; canTry: boolean; onClose: () => void
}) {
  if (!model) return null
  const facts: [string, string][] = [
    ["Maker", model.maker],
    ["Price of a million tokens", priceOf(model)],
    ["Fits", model.context ? `${model.context.toLocaleString("en-US")} tokens (${tokens(model.context)})` : "Unknown"],
    ...(model.leaves ? [["Leaves on", model.leaves] as [string, string]] : []),
  ]
  return (
    <Dialog
      open size="wide" title={model.name} text={model.about || undefined} onClose={onClose}
      beside={manages && <Badge tone={on ? "ok" : "off"}>{on ? "On" : "Off"}</Badge>}
    >
      <div className="mt-4 flex items-center gap-2 rounded-lg border border-border px-3 py-2">
        <code className="min-w-0 flex-1 font-mono text-[12px] wrap-anywhere">{model.id}</code>
        <CopyButton text={model.id} what="Model id" />
      </div>
      <dl className="mt-4 grid gap-x-6 gap-y-2 sm:grid-cols-[auto_1fr]">
        {facts.map(([name, value]) => (
          <div key={name} className="contents">
            <dt className="text-muted-foreground">{name}</dt>
            <dd className="wrap-anywhere">{value}</dd>
          </div>
        ))}
      </dl>
      {model.rises && <p className="mt-3 text-[13px] text-muted-foreground">Long questions cost more for each token.</p>}
      {!model.fixed_price && !model.gone && (
        <p className="mt-3 text-[13px] text-muted-foreground">{"It can't be switched on: without a fixed price a spending limit couldn't hold."}</p>
      )}
      <div className="mt-4 flex flex-wrap gap-1.5">{abilities(model).map((ability) => <Badge key={ability}>{ability}</Badge>)}</div>
      {canTry && on && model.kind === "chat" && model.fixed_price && <TryModel id={model.id} />}
    </Dialog>
  )
}
