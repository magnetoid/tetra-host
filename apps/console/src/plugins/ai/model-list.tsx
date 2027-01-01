"use client"

import { useState } from "react"
import { toast } from "sonner"

import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Field } from "@/components/ui/field"
import { Input } from "@/components/ui/input"
import { Select } from "@/components/ui/select"
import { Switch } from "@/components/ui/switch"
import { Cell, Row, Table } from "@/components/ui/table"
import type { LlmModel } from "@/contract/llm-models"
import { api, reasonOf } from "@/lib/api-client"

import { ModelDialog } from "./model-dialog"
import { ABILITIES, abilities, find, PRICES, priceOf, tokens, type Wanted } from "./model-words"

const AT_ONCE = 50
const ANY: Wanted = { words: "", maker: "", ability: "", price: "" }

/** Models to look through. Who `manages` them has a switch for each. */
export function ModelList({ models, manages, canTry }: { models: LlmModel[]; manages: boolean; canTry: boolean }) {
  const [changed, setChanged] = useState<Record<string, boolean>>({})
  const [busy, setBusy] = useState<ReadonlySet<string>>(new Set())
  const [onlyOn, setOnlyOn] = useState(false)
  const [wanted, setWanted] = useState(ANY)
  const [most, setMost] = useState(AT_ONCE)
  const [open, setOpen] = useState<LlmModel | null>(null)

  const isOn = (model: LlmModel) => changed[model.id] ?? model.on
  const on = models.filter(isOn)
  const found = find(onlyOn ? on : models, wanted)
  const makers = [...new Set(models.map((m) => m.maker))].sort((a, b) => a.localeCompare(b))
  const known = ABILITIES.filter((a) => models.some((m) => abilities(m).includes(a)))

  function look(next: Partial<Wanted>) {
    setWanted((now) => ({ ...now, ...next }))
    setMost(AT_ONCE)
  }

  async function change(model: LlmModel, next: boolean) {
    setBusy((now) => new Set(now).add(model.id))
    try {
      await api("/admin/ai/models", { method: "PUT", body: { id: model.id, on: next } })
      setChanged((now) => ({ ...now, [model.id]: next }))
      toast(next ? `${model.name} is on.` : `${model.name} is off.`)
    } catch (error) {
      toast.error(reasonOf(error))
    }
    setBusy((now) => new Set([...now].filter((id) => id !== model.id)))
  }

  return (
    <div className="grid grid-cols-[minmax(0,1fr)] gap-4">
      {manages && (
        <div role="group" aria-label="Which models" className="flex flex-wrap gap-2">
          {[false, true].map((only) => (
            <Button
              key={String(only)} variant={onlyOn === only ? "primary" : "secondary"} aria-pressed={onlyOn === only}
              onClick={() => (setOnlyOn(only), setMost(AT_ONCE))}
            >
              {only ? `Switched on (${on.length})` : `All models (${models.length})`}
            </Button>
          ))}
        </div>
      )}
      <div className="grid gap-3 sm:grid-cols-2 wide:grid-cols-[minmax(0,1fr)_repeat(3,180px)]">
        <Field label="Search models" hideLabel>
          <Input type="search" placeholder="Search by name or maker" value={wanted.words} onChange={(event) => look({ words: event.target.value })} />
        </Field>
        <Field label="Maker" hideLabel>
          <Select value={wanted.maker} onChange={(event) => look({ maker: event.target.value })}>
            <option value="">All makers</option>
            {makers.map((maker) => <option key={maker}>{maker}</option>)}
          </Select>
        </Field>
        <Field label="What it can do" hideLabel>
          <Select value={wanted.ability} onChange={(event) => look({ ability: event.target.value })}>
            <option value="">Can do anything</option>
            {known.map((ability) => <option key={ability}>{ability}</option>)}
          </Select>
        </Field>
        <Field label="Price of a million tokens" hideLabel>
          <Select value={wanted.price} onChange={(event) => look({ price: event.target.value })}>
            {PRICES.map(([value, label]) => <option key={value} value={value}>{label}</option>)}
          </Select>
        </Field>
      </div>
      {found.length === 0 ? (
        <p className="text-muted-foreground">
          {onlyOn && on.length === 0 ? "No model is switched on yet." : "No model matches. Try other words or another filter."}
        </p>
      ) : (
        <Table label="Models" columns={["Model", "Price of a million tokens", "Fits", "Can do", ...(manages ? ["On"] : [])]}>
          {found.slice(0, most).map((model) => (
            <Row key={model.id}>
              <Cell className="w-full @2xl:w-auto">
                <button type="button" onClick={() => setOpen(model)} className="cursor-pointer text-left font-medium wrap-anywhere hover:underline">
                  {model.name}
                </button>
                <div className="font-mono text-[12px] text-muted-foreground">{model.id}</div>
                {model.leaves && <div className="mt-1 text-[13px] text-status-warn">Leaves on {model.leaves}</div>}
              </Cell>
              <Cell className="@2xl:whitespace-nowrap">{priceOf(model)}</Cell>
              <Cell className="text-muted-foreground @2xl:whitespace-nowrap">{model.gone ? "" : `${tokens(model.context)} tokens`}</Cell>
              <Cell className="w-full @2xl:w-auto">
                <span className="flex flex-wrap gap-1.5">{abilities(model).map((ability) => <Badge key={ability}>{ability}</Badge>)}</span>
              </Cell>
              {manages && (
                <Cell>
                  <Switch
                    aria-label={`${model.name} is on`} checked={isOn(model)} disabled={busy.has(model.id) || (!model.fixed_price && !isOn(model))}
                    onCheckedChange={(next) => change(model, next)}
                  />
                </Cell>
              )}
            </Row>
          ))}
        </Table>
      )}
      {found.length > most && <div><Button onClick={() => setMost(most + AT_ONCE)}>Show more</Button></div>}
      <ModelDialog key={open?.id} model={open} on={open ? isOn(open) : false} manages={manages} canTry={canTry} onClose={() => setOpen(null)} />
    </div>
  )
}
