# LLM models: design

Status: waiting for the owner's approval. Asked for on 2027-01-01: a page "LLM models" on the left; once an OpenRouter key
is added it shows every model there is, and the ones switched on can be used for inference.

It is the first part of the AI gateway planned on 2026-12-26, made smaller. Decisions from then that stay: apps call our own
address, every key has a monthly limit, teams aren't told which source is behind it.

## The page

"LLM models" in the left menu, from the `ai` plugin.

| Who | Sees |
|---|---|
| Platform admin, no key yet | One field for the OpenRouter key. It is checked with a request that costs nothing, kept encrypted, and shown afterwards only by its last four characters |
| Platform admin, with a key | Every model with a switch, search, filters (maker, price, what it can do), and "Switched on" as a tab of its own. Replace or remove the key |
| Everybody else | Only the models that are switched on |

A row: name and id, how much text fits, price per million tokens in and out, what it takes and can do. A model opens in a
window with its description, a box to try it with one message, and how to call it.

Nothing is switched on at first. Models without a fixed price can't be switched on: what they cost can't be held back.

## Using a model

- `GET /ai/v1/models`, `POST /ai/v1/chat/completions` and `POST /ai/v1/embeddings` at the panel's address, in the form of
  OpenAI's API, streaming included. Ordinary libraries work by changing the address and the key.
- A key belongs to a project, has a monthly limit in dollars, works only at this address, and is shown once.
  They are made where AI keys are made today: the project's AI access.
- For each request: the key, the model switched on, and the most it can cost held back from the key's month and the
  account's credit. Then it is passed on, the real cost is charged, and the rest is let go.
- When somebody hangs up in the middle we read on to the end, since it is charged as well.
- Questions and answers are neither stored nor logged; the model, sizes, cost and time are.
- Errors are ours and name no source.

## Approaches

| | Trade-off |
|---|---|
| Only the page and the switches | Small, but a switch would change almost nothing: apps still couldn't use the models |
| **The page and our address, in the panel** | Models work from apps. A restart of the panel cuts off answers under way |
| Our address as a service of its own | No cut at a restart, but one more service to run. The address stays the same, so it can come later |

## Who may use it

OpenRouter's terms (2026-08-31, 7.4) forbid reselling API access to models. So models answer only for the platform's own
accounts, which a platform admin marks, until OpenRouter agrees in writing. Their use is counted and shown, and only the
monthly limits apply.

## Not now

Other sources, AI agents, putting a key into an app's variables by itself, charging customers, a margin.

## How it is built

- `app/modules/ai/`: `source.py` (the key), `models.py` (the list and the switches), `gateway.py`, `charging.py`.
- Tables, one migration: the source's key, models that are on, our keys (only their hash) and accounts that may use it.
- The key from the server's settings keeps working until one is entered on the page.
- `tetra ai models [--on] | on | off`; the sample backend answers the same. AI apps may look, not switch.
- Order: 1. the page, the key and the switches; 2. our address and its keys. One pull request each, released together.

## Checks

Tests use a stand-in for the source: two requests at once can't pass a limit together, a model that is off answers 404, a
hung-up request is charged, no answer or log holds a key, no answer for a team names the source. Before release, with the
owner's yes: one real key with a $1 limit and one small request.
