# AI apps connect by signing in

Status: approved on 25 December 2026. The second half of stage 3 of the development plan, moved before the rest of the first half at the owner's wish. It builds on ADR 0012 and ADR 0021.

## Why

Everybody can connect AI apps at `{BASE_URL}/mcp` today, but nobody has. It takes a key made by hand, and Claude on the web and ChatGPT expect a sign-in. The server also speaks only older versions of MCP, and its tools mostly look.

Goals:

- Enter the address in Claude or ChatGPT, sign in, choose what it may do, done. No key to copy.
- What holds for keys holds for these connections: roles, teams, plugins, limits, Activity, "Disconnect".
- Newer and older apps both work at the same address.
- An AI app can take somebody from an empty project to a running app with a domain.

Not in this work: the platform's own rights for an AI, anything that costs money, DNS changes, deleting apps, databases, projects or volumes, restoring backups, an agent of our own.

It would be a failure if somebody could be led to connect a stranger's app without seeing whose it is, or if a connection could do more than the person allowed.

## What the person sees

1. In Claude or ChatGPT they enter `https://panel.example.com/mcp` and press Connect.
2. The console opens. Whoever isn't signed in signs in first, by password and code or through their team's provider, and comes back here. (The way through a provider forgets today where the person was going. It will remember, in a cookie beside its state.)
3. One screen:

```
Connect Claude to Tetra?

  Claude        claude.ai
  You           olive@acme.example, team Acme      Use another account

  Name          [ Claude                 ]
  It may        (•) Only look
                ( ) Look and make changes

  What it reads, such as names, addresses and logs, goes to the company that runs it.
  It ends when you disconnect it, or when it isn't used for 90 days.

  [ Connect ]  [ Cancel ]
```

4. They are back in Claude, connected.

The app's name is what the app calls itself, so the address it belongs to stands next to it, always. If the answer goes to another host than that, the screen names it too: "Goes to example.net". If the answer goes to a program on the person's own computer, the screen says: "This goes to a program on this computer. Go on only if you just started it there." If the team lets AI apps only look, the second choice isn't there, and the screen says why.

The page "AI apps" starts with the address and what to do in Claude, ChatGPT and Claude Code (`claude mcp add --transport http tetra ADDRESS`). Keys move below, as "For apps that can't sign in". The list shows both kinds, with the app's address for those that signed in. The warning about Team and Enterprise plans stays only with keys: with a sign-in, everybody connects as themselves.

## How it works

### Addresses

| Address | What |
|---|---|
| `{BASE_URL}/.well-known/oauth-protected-resource` and `…/oauth-protected-resource/mcp` | `resource` = `{BASE_URL}/mcp`, `authorization_servers` = [`{BASE_URL}`], the two scopes |
| `{BASE_URL}/.well-known/oauth-authorization-server` | `issuer` = `{BASE_URL}`, the addresses below, `S256`, `none` as the only client authentication, `client_id_metadata_document_supported` and `authorization_response_iss_parameter_supported` true |
| `{CONSOLE_URL}/connect` | the authorization endpoint: the screen above |
| `{BASE_URL}/oauth/token` | code or refresh token for a new pair, form-encoded |
| `{BASE_URL}/oauth/revoke` | the app disconnects itself |

`/mcp` answers 401 with `WWW-Authenticate: Bearer resource_metadata="…", scope="tetra:read tetra:write"`. The scopes are `tetra:read` and `tetra:write`; `offline_access` is listed only with the authorization server. Whatever the app asks for, the person decides, and the answer's `scope` says what they chose.

`CONSOLE_URL` is a new setting. Without it these addresses answer 404 and only keys work. Nothing changes in nginx.

Switching the plugin off, for everybody or one team, is a pause, as it is for keys. `/oauth/token` then answers 503 `temporarily_unavailable` and leaves the refresh token unused, so nobody has to connect again afterwards. The same holds for a stopped team.

The token and revoke addresses use no cookies, so they are exempt from the check against other websites (`app/csrf.py`), by their exact paths.

### Who is asking

The app's `client_id` is an https address where it describes itself (Client ID Metadata Document). The panel fetches it, checks that `client_id` in it is exactly that address, and accepts only a `redirect_uri` that is listed there. Exactly equal, except that for `http://localhost`, `127.0.0.1` and `[::1]` the port may differ, because programs on a computer take a free one. Before that, only `https:` addresses pass, and `http:` ones on those three hosts. Everything else is refused, above all `javascript:`, which would run in the signed-in console.

Fetching an address somebody gives is dangerous, so: https on port 443 only, no name or password in it, a public IP address that is checked and then used for the connection itself, no redirects, 5 seconds, 10 KB, JSON only. Kept for as long as its headers say, from 5 minutes to a day. A failure isn't kept. The panel fetches only for a signed-in person, at most 10 times in 5 minutes for each.

If the app or its `redirect_uri` can't be verified, the person sees why on our page and is sent nowhere. Every other refusal is shown on our page too, with a "Go back" button that takes `error`, `state` and `iss` to the app. We never send anybody on without a click: anybody can describe an app, so a link to our address could otherwise lead to theirs.

Only a session that began with a sign-in can approve, never an API key or an AI app. The usual check of who is asking accepts keys too, so this needs one of its own. The approval is an ordinary request of the console, so its checks against other websites hold. The page can't be shown inside another one (`frame-ancestors 'none'`).

### Codes and tokens

- A code works once, for 60 seconds, only with the same `client_id`, `redirect_uri` and PKCE proof (`S256`, required). If it is used again, the connection it made ends.
- An access token works for an hour, a refresh token until the connection ends. Each refresh gives a new pair. An old refresh token used again ends the connection. The exception is for a lost answer: within 60 seconds, and only while the new pair hasn't been used, the old one gets another pair, which takes the place of the first. A pair replaced like this gets `invalid_grant` and ends nothing, so an app that asks twice at once isn't thrown out.
- `resource` has to be `{BASE_URL}/mcp`. If it is missing, that is assumed, because there is only one.
- All are random, stored only as hashes, and none works for the API, as with keys. They can't be guessed, so there is no limit on failures: all of Claude comes from few addresses, and one limit would stop everybody.
- A dead refresh token gets `invalid_grant`, so the app asks the person to connect again.

### What is stored

A connection is a row of `api_tokens` with `kind = mcp`, like a key, plus `client_id`. So the list, "Disconnect", the owner's way to cut a member off, limits and Activity work as they are. Its own `token_hash` fits no secret, so finding the connection by an access token is new, and leads into the same checks at every request. Each noted use moves `expires_at` to 90 days ahead, at most a year after the connection was made. That is how it ends when it isn't used, without another rule.

Two new tables: `ai_app_codes` and `ai_app_tokens` (connection, access or refresh, hash, until when, used when). The scheduler removes what is over.

The same app may be connected more than once, because a person can have two computers. The second is suggested as "Claude 2", and the name can be changed on the screen.

A person who is removed, moves to another team or whose team is stopped: as with keys today. A new password doesn't end connections; the profile already says that AI apps have their own list.

### Newer MCP, next to the older

`/mcp` and `tetra mcp serve` also speak 2026-07-28. A request that names its version in `_meta` is new; `initialize` is old. For new ones:

- `server/discover` with the versions, what the server can do, and a short text on how to work with Tetra. The same text goes into the answer to `initialize`.
- Every result has `resultType`. `tools/list` and `server/discover` also have `ttlMs` (5 minutes) and `cacheScope: private`, because the list depends on what the connection may do.
- `MCP-Protocol-Version`, `Mcp-Method` and `Mcp-Name` are checked against the body. Wrong ones get `-32020`, an unknown version `-32022` with those that work, an unknown method `-32601` with 404.

Older apps get what they get today. GET and DELETE stay 405.

### Tools

Each tool gets a title and says whether it can destroy something, so that apps can ask before the right ones. For ChatGPT each one also names the scope it needs.

New, all through the same `/api/v1`:

| Looks | Changes, with `confirm=true` |
|---|---|
| `list_templates`, `app_settings`, `list_jobs`, `team_activity`, `list_members` | `create_project`, `create_environment`, `install_template`, `start_app`, `stop_app`, `change_app_settings`, `add_domain`, `check_domain` |

What a template makes up as a password isn't in the answer: it says where in the console it is. Scheduled jobs and uptime monitors are left out of the changes, because a repeated call to any address is a way to carry data out unseen.

The confirmation stays the AI's word that the person agreed. That is why "Only look" is suggested, and why nothing that can't be undone is on the list, except deleting mail domains, aliases and previews, which is there today.

### This repository's own MCP setting

`.mcp.json` starts `torsor-helper` with a folder that no longer exists. It will use the folder it is started in.

## Approaches

**Who signs people in.** Chosen: the panel itself, with its own small set of addresses. A service such as Auth0 or Keycloak would be one more thing to run, and would have to know our teams and roles. The panel's sign-in for webmail (`app/modules/oidc/`) has one fixed client with a secret, and telling the two apart inside it would cost more than it saves.

**How apps introduce themselves.** Chosen: only by their own address (CIMD). Claude and ChatGPT both do. Letting any app register itself (DCR) would reach some older apps, but it is deprecated since July 2026, and it lets anybody fill our database and call themselves Claude with nothing to check. Those apps use a key.

**Tokens.** Chosen: random ones, looked up at each request. Signed ones (JWT) save a lookup, but would work on after "Disconnect".

**The screen.** Chosen: in the console, where people are signed in already. In the backend it would be a new page in the old look, with a sign-in of its own.

## Order

1. Signing in, with the screen, the page and `.mcp.json`. One pull request, one migration.
2. Newer MCP.
3. New tools.

Each lands on its own. After the first, the owner connects a real Claude and a real ChatGPT: they can only reach the live panel, so tests before that use a stand-in app that follows the same rules.

One thing only the live test can show: ChatGPT's own description prefers to sign its requests with a key (`private_key_jwt`), but lists `none` as well, which is what we offer. If it insists, checking that signature is a small addition to the first part. The descriptions of Claude and Claude Code ask for `none` (all three read on 25 December 2026).

If a deploy is rolled back, connections made meanwhile stop working and come back with the next deploy. An older version can't mistake them for keys.

## In the CLI

`tetra mcp keys` lists connections of both kinds, `tetra mcp disconnect` ends either. Connecting by sign-in happens in the AI app. ADR 0025 records all this and replaces the last paragraph of ADR 0021.

## Done when

- Claude on the web, Claude Code and ChatGPT connect to the live panel with nothing but the address.
- "Disconnect" stops the next request, also with a token that was just made.
- Tests show: a `redirect_uri` that isn't listed or isn't a web address is never followed, nobody leaves our page without a click, a code and an old refresh token work once, the fetch can't reach a private address, a connection that only looks can't change anything, and no token works at `/api/v1`.
- The same tests of protocol run for the old and the new version, over HTTP and on the command line.
