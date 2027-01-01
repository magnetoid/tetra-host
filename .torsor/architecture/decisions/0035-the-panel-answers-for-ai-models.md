---
type: decision
status: accepted
tags:
- adr
links:
- 0020-plugins-declare-the-panel-and-are-switched-per-platform-and-team
created: '2027-01-01T00:00:00'
updated: '2027-01-01T00:00:00'
rules:
- id: tetra-ai-source-unnamed
  description: Nothing that a team or its apps get says where the AI models come from. Only platform admins see the source,
    on the page LLM models. Answers and errors of /ai/v1 are put together anew in app/modules/ai/gateway.py, never passed on
    as they are.
  severity: error
- id: tetra-ai-hold-first
  description: A request to a model is sent only after the most it can cost is held from its key, in one UPDATE with the
    limit as its condition (app/modules/ai/charging.py). What a request may have in it is a list of what is known
    (asking.py); add to it only what can't make an answer cost more than is held.
  severity: error
- id: tetra-ai-no-texts
  description: Questions to AI models and their answers are neither stored nor logged, also not in errors.
  severity: error
---

# ADR 0035: The panel answers for AI models at its own address

## Context
Teams got keys of OpenRouter itself. They showed who is behind the models, worked for every model there is, and their use
was known only by asking. The owner wanted a page where a platform admin adds a key and switches on the models on offer, and
apps that ask them without learning where they come from.

## Decision
- A platform admin enters one key and switches models on. Nothing is on at first, and nothing without a fixed price.
- Apps ask at `/ai/v1`, in the form of OpenAI's API, with a key that the panel makes and limits itself.
- The most that a request can cost is held before it is sent, and the true cost charged after. So a limit holds also when many
  ask at once. An answer is read to its end when the app hangs up, because it is paid for.
- Only accounts that a platform admin lets in may use it: the source's terms forbid selling access on.
- It runs in the panel's own process. What is held counts only for the process that held it, so a restart lets it go.

## Consequences
- A restart cuts off answers under way, and those aren't charged to their key. The key at the source needs a limit too.
- More than one process of the panel would make limits loose. Before that, holds need a table of their own.
- Keys that OpenRouter made before still work and are listed beside the new ones. New ones are made there only while the
  panel has no key of its own to ask with.

## Alternatives
- Only the page and its switches: a switch would have changed nothing for apps.
- A service of its own for the address: no cut at a restart, but one more to run. The address stays the same, so it can come.
