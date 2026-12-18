# Hugging Face models: design

Status: approved by the owner on 2026-12-18, models in the US.

**The owner decides with the approval:** models run in the US. On 2026-12-16 none of the machines that Hugging Face
has tested these models on was available in the EU. What your apps send to a model, customers' data included,
would be processed there. Models in the EU are possible later, on two kinds of smaller machine and with settings
that we'd have to test ourselves.

## What and why

A plugin, "Hugging Face", that starts an AI model from huggingface.co on a rented machine and gives
apps an address and a key for it. The machine is an Inference Endpoint: Hugging Face runs it and bills
the owner's account there by the minute. The owner asked for models to be deployed from the panel, and
chose rented machines over running them on their own server, which has no usable graphics card.

**Goals**

- From "+ New" to a model that an app can call, without opening huggingface.co.
- The cost is visible before and while a model runs, and can't run away.
- The Hugging Face token never leaves the backend.

**Not in this version**

- Customer teams. Renting costs the owner real money, and charging it on needs prices and prepaid credit
  first. The billing ledger and the credit wallet already exist for that later step.
- Images, speech and other kinds of model: text only.
- Models outside Hugging Face's own list of tested ones, and models whose licence must be accepted there first.
- Models on the own server, Spaces, training, and more than one machine per model.

**It has failed if** a forgotten model produces a surprising bill, or an app can read the token.

## Approaches

| | How | Trade-off |
|---|---|---|
| A. On the own server | llama.cpp as a normal app | No extra cost, but small models only, and it slows the sites next to it |
| **B. Inference Endpoints (chosen by the owner)** | The panel calls Hugging Face's interface | Large models and real speed, paid by the hour |
| C. Spaces | Run ready-made demo apps | They run other people's code, and many need a graphics card |

Within B, how an app reaches its model:

| | How | Trade-off |
|---|---|---|
| B1. Directly, with a Hugging Face token | The app gets the token | The token opens everything it has rights to |
| B2. Directly, without a check | A public address | Anybody who finds it can start the machine, at the owner's cost |
| **B3. Through the panel (this design)** | The app has a key for this one model, and the panel adds the token | Requests pass through the panel, which can stop them |

B3 also makes the spending limit real: without the panel nothing reaches the model, so it goes idle and
stops by itself.

## What you see

**+ New, Hugging Face model**

1. Search Hugging Face's list of tested models (its Inference Catalog: 70 text models on 2026-12-16). For
   each, Hugging Face has tested which software and which machine run it.
2. See the machine, that it is in the US, and its price per hour, all read live. On 2026-12-16 ten small models
   ran for $0.80 per hour. Larger ones started at $1.80, and the largest cost $40.
3. Set the monthly limit. It is required. The form shows how many hours it buys.
4. **Start model**, with the price per hour next to the button.

**In the project**, a tab "Models": state (Starting, Running, Asleep, Paused, Failed), the estimated cost
this month against the limit, the address, the keys by name, a box to try the model, its log, and Pause,
Resume and Delete. A card on the project's overview shows the state and cost.

**Use in an app** makes a key for that app, writes it with the address into the app's variables
(`OPENAI_API_KEY`, `OPENAI_BASE_URL`) after asking, and says that the app needs a new deployment.

## Keeping the cost under control

- A model sleeps after 15 minutes without a request, and costs nothing while asleep. The next request
  wakes it, which takes some minutes. The panel answers 503 with a clear message and `Retry-After` until then.
- One machine per model, always.
- Every minute the panel reads each model's state and adds the price of that minute while the machine is
  starting or running. This is an estimate: Hugging Face's invoice counts.
- At 80% of a limit, the plugin's screens show a warning, and the team's webhook gets it if one is set up.
  The panel sends no email. At 100% the panel pauses the model, refuses requests with 402,
  and only a person can resume it, after raising the limit or in the next month.
- A second limit covers all models together. It is `HUGGINGFACE_MONTHLY_LIMIT_USD`, with a default of $50.
- If Hugging Face doesn't answer, the last known state keeps counting, so the estimate errs on the high side.
- Deleting a model deletes it at Hugging Face first. If that fails, the model stays in the list with the reason.
- Endpoints at Hugging Face that the panel didn't create are never touched.

Switching the plugin off hides its screens and refuses requests. Running models then fall asleep within
15 minutes. The plugin manager says so (`pauses`).

## Who may use it

Platform admins only. The plugin system knows this audience already, so the core doesn't change. It is checked
on every endpoint, and the models belong to the platform's own team. Starting, pausing and deleting a model,
changing a limit and making a key are in the activity log.

## Parts

| Part | What it does |
|---|---|
| `app/services/huggingface.py` | Client through `request_json`: the list of tested models, machines and prices, and an endpoint's create, read, pause, resume, delete and log |
| `app/modules/huggingface/` | Plugin manifest, routes, `service.py` (rules), `costs.py` (counting and limits), `gateway.py` |
| `HostedModel`, `HostedModelKey`, `HostedModelMonth` | A model with its environment, machine, price and limit; its named keys as hashes; and its cost per month. One Alembic migration |
| `gateway.py` | `/api/v1/models/{id}/v1/chat/completions`, `completions` and `models`, in the format of OpenAI's API, streaming included. Takes only the model's own keys |
| `apps/console/src/plugins/huggingface/` | The screens above, and the same endpoints in the sample backend |
| `tetra models` | `search`, `list`, `start`, `pause`, `resume`, `limit`, `key`, `logs`, `rm` |
| MCP | Reading only: starting a model costs money (ADR 0012) |

Settings: `HUGGINGFACE_TOKEN`, `HUGGINGFACE_NAMESPACE` (the account or organisation that pays) and the limit
above. Without a token the plugin shows what to set up. `ENABLE_PROVIDER_ACTIONS` guards every change, as
for other providers.

A model can have several keys, one per app. A key is shown once and kept as a hash, and revoking one leaves the
others working.
The gateway forwards no headers or cookies of the panel, limits the size of a request, and doesn't store or
log what is asked or answered.

## What the owner does

1. Add a way to pay at huggingface.co.
2. Create a token there that may only manage and call Inference Endpoints, and put it into the server's `.env`.
3. If a machine is shown as not available to the account, ask Hugging Face for quota.

## Checks

- Tests first, against a stand-in for Hugging Face. The important ones: the limit pauses a model, a paused
  model isn't woken by a request, another team gets 404, and the token appears in no answer, log or error.
- The browser test covers starting, trying, pausing and deleting a model with the stand-in.
- **Before anything else is built,** one try with the owner's token on the cheapest machine. Expected cost:
  under $1. It answers two questions that the documentation leaves open:
  1. Which access mode lets only the owner's account call a model? The guide and the interface use "private"
     and "authenticated" differently. If there is no such mode, we stop and the owner decides.
  2. Can a tested model be started with our sleep time and one machine at most from the first minute?
- The same try once more with a text model on a graphics card before going live. Expected cost: about $1.
- Hugging Face calls the list of tested models experimental. If it changes, starting new models fails with a
  clear message, and running ones go on.

## My calls, to correct

- Only for platform admins at first.
- Only Hugging Face's tested models, because a wrong guess at the machine costs money and then fails.
- 15 minutes until sleep, and $50 a month for all models together.
- Models belong to a project, like databases.
- The earlier decision was that new AI features wait for Janus. The owner's request is taken as an exception.
