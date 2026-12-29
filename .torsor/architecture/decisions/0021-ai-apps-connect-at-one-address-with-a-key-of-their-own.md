---
type: decision
status: accepted
tags:
- adr
links:
- 0012-mcp-is-the-third-product-surface-writes-are-double-gated-allow-writes-confirm
- 0020-plugins-declare-the-panel-and-are-switched-per-platform-and-team
created: '2026-12-23T00:00:00'
updated: '2026-12-23T00:00:00'
rules:
- id: tetra-ai-app-keys-separate
  description: A key of an AI app (api_tokens.kind = mcp) works only at /mcp, and an API key never does.
    Look keys up through ApiTokenService with the right kind, never in the table directly.
  severity: warn
- id: tetra-mcp-tools-from-one-list
  description: The tools of /mcp and of `tetra mcp serve` are one list, TOOLS in tetra_cli/tools/. An
    argument that isn't free text (_FREE_TEXT in tetra_cli/mcp.py) becomes part of an address and must look like an id.
  severity: warn
---

# ADR 0021: AI apps connect at one address, with a key of their own

## Context
`tetra mcp serve` (ADR 0012) needs the CLI on the person's own computer, so it doesn't work with Claude on the web or a phone. The owner asked for MCP for each person.

## Decision
The panel answers MCP at `{BASE_URL}/mcp` (Streamable HTTP, plain JSON, no sessions; `app/modules/mcp/`). Everybody uses the same address and the key says who is asking. A person makes one key per AI app, for 30, 90 or 365 days, that only looks unless they allow changes.

The tools are those of `tetra mcp serve`. They reach the panel through its own `/api/v1`, asked from inside the process, with the key's id in the ASGI scope (`tetra.ai_app`), where nobody outside can put it. `get_current_api_admin` checks the key, the person and their team again for each of these requests. ADR 0012's double gate stays: the key must allow changes, and each call must pass `confirm=true`.

An AI never gets the platform's rights, because what it reads (a log line, a commit message) can mislead it. The key of a platform admin acts as an owner of their own team, and `TenantResourceFilter` doesn't open other teams to it, not even for the platform's team. It also gets the plain diagnosis of a failure, not the one that costs the platform money.

What a tool answers is checked as well as what it is asked: a repository's address comes without its password, a webhook's as its host, and setting a variable doesn't list the others.

One person has at most 4 of the 16 places for tools at a time.

`audit_events.through` names the AI app. It is filled from a context variable, so whoever writes an event needn't think of it, and work that goes on in the background keeps it.

## Consequences
Roles, plugins, plans and tenant isolation hold for AI apps without code of their own. Checking arguments became necessary: `ID/connection?x=` as a database's id would have read its password. `tests/test_mcp.py` tries this on every tool, new ones included.

The confirmation is only as good as the AI's word that the person agreed. That is why "Only look" is the suggested choice.

MCP 2026-07-28 isn't answered yet: such clients get a 400 and fall back to `initialize`. Apps can also sign in instead of using a key: ADR 0028.
