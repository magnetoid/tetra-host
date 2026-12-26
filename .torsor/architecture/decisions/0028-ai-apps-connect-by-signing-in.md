---
type: decision
status: accepted
tags:
- adr
links:
- 0021-ai-apps-connect-at-one-address-with-a-key-of-their-own
created: '2026-12-26T00:00:00'
updated: '2026-12-26T00:00:00'
rules:
- id: tetra-ai-app-address-checked
  description: Send nobody to an AI app's address before it is found in the app's own description (clients.py), and never
    without the person's click. The console checks it once more in leaveForApp.
  severity: error
- id: tetra-fetch-strangers-safely
  description: Fetch an address that somebody from outside gave only with app/services/public_fetch.py, which connects to
    the public IP address it checked.
  severity: error
---

# ADR 0028: AI apps connect by signing in

## Context
With ADR 0021 an AI app needs a key that a person makes and copies. Claude on the web and ChatGPT expect the address to
be enough: they send the person to sign in and get a token of their own (OAuth 2.1, as MCP describes it).

## Decision
The panel signs people in itself, with a small set of addresses (`app/modules/mcp/oauth.py`). The screen that asks is
`/connect` in the console, where people are signed in already. `CONSOLE_URL` says where that is, and switches it on.

An app is known by its own https address, where it describes itself (Client ID Metadata Document). The screen always
shows that address beside the name the app gives itself. The answer goes only to an address in that description. If the
app can't be verified, the person sees why and is sent nowhere. If something else is wrong, "Go back" takes the reason to
the app. Nobody is sent on without a click, because anybody can describe an app and link to us.

Two ways of leading somebody to that click are closed. A name that contains another website, or nothing visible, is
replaced by the app's own. And "Connect" works only after the page has been in front for a second, because a window laid
over it and closed in the middle of a double click would bring the second click there; `frame-ancestors` doesn't stop it.

Only a session that began with a sign-in can say yes, never an API key or an AI app.

A connection is a row of `api_tokens` with `kind = mcp`, like a key, plus `client_id`. So the list, Disconnect, an
owner's way to cut somebody off, limits and Activity work without code of their own. Codes and tokens are random, stored
as hashes, and looked up at each request (`connections.py`). A used code or an old refresh token used again ends the
connection. Within 60 seconds, and only while the new pair hasn't been used, an old refresh token gets another pair,
because an answer can get lost.

## Ways not taken
- **Auth0, Keycloak**: one more thing to run, which would have to know our teams and roles.
- **The panel's sign-in for webmail** (`app/modules/oidc/`): it has one fixed client with a secret.
- **Apps that register themselves** (DCR): deprecated since July 2026, and anybody could fill the database or call
  themselves Claude with nothing to check. Such apps use a key.
- **Signed tokens** (JWT): they would work on after "Disconnect".
- **`private_key_jwt`**: not checked, so not listed. ChatGPT prefers it where both sides list it.

## Consequences
The panel makes requests to addresses that strangers choose. They go through `public_fetch.py`: https on port 443, a
public address that is checked and then used, no redirects, 5 seconds, 10 KB.

A stolen database shows no token. A stolen refresh token works until either side uses the old one again.
