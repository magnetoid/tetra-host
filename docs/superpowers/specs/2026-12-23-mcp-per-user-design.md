# AI apps: MCP for each person

Status: approved by the owner on 2026-12-23. Step 1 is being built; step 2 comes after backups.

## Why

MCP lets an AI app such as Claude look at a person's projects and act on them. Tetra has it today only through the `tetra` program: each person must install it and start it on their own computer, and it doesn't work with Claude on the web or on a phone.

With this, each person connects their own AI app to one web address. The AI acts **as that person**: it sees their team and may do only what they may do.

I took "MCP per user" to mean this. If you meant that each user should be able to host MCP servers of their own on Tetra, that is a different feature.

## What people get

Their account gets a second page beside Your profile: **AI apps**.

```
Your profile   AI apps

Connect an AI app
  Address   https://panel.cloud-industry.com/mcp              Copy
  Name      [ Claude on my laptop ]
  It may    (o) Only look    ( ) Look and make changes
  Until     [ 90 days ]                                       Make a key

Connected
  Claude on my laptop   Only look    Used today, 14:02        Disconnect
  Claude Code           May change   Used on 12 Dec           Disconnect
```

After making a key, the page shows it once, with short steps for Claude and Claude Code.

## Checked on 2026-12-23

- `panel.cloud-industry.com` reaches the backend from outside. The console's address doesn't, so MCP belongs on the panel's.
- The present server has 44 tools: 30 only look, 14 change something.
- Claude's own help pages say that it accepts a personal key as well as a sign-in, on the web, on the desktop and on phones, and that it connects from Anthropic's servers, not from the person's computer.
- Claude Code accepts a key too. For ChatGPT only a sign-in is documented. Cursor's pages couldn't be read.
- The newest version of MCP (2026-07-28) allows a simple server that answers each request on its own.

## Approaches

| | How | Good | Bad |
|---|---|---|---|
| **A. A key first, then a sign-in** (recommended) | Step 1: each person makes a key for each AI app. Step 2: they only paste the address, sign in to Tetra and press Allow | Step 1 is small and already works with Claude. Step 2 adds ChatGPT and saves handling a key | Two steps |
| B. Only a sign-in | Step 2 alone | Nothing to copy | Much more work before anybody can use it, and scripts still need a key |
| C. Only the present API keys | They work at the new address as they are | Almost no work | One key would open everything. Nobody sees which AI app did what |

## How it works

- **One address for everybody.** The key says who is asking. Switching a person off, or removing them from the team, stops their AI apps at once.
- **A key for an AI app is only for that.** It doesn't work for the API or the command line, and API keys don't work at this address. Expiry is 30, 90 or 365 days; 90 is suggested.
- **The same tools** as today, from one list, so new tools appear in both. Each goes through the same checks as the panel: team, role, plugins that are off, and the plan's limits.
- **Two yeses for a change, as today.** The key must allow changes, and each call must confirm that the person agreed. "Only look" is the suggested choice, and such a key isn't even shown the tools that change things. Members never get more than members may do.
- **Never offered to an AI:** what costs money, platform admin, editing DNS records, reading passwords or the values of secrets, restoring a backup, and AI keys themselves. Setting up a mail domain still adds its DNS records by itself, as today.
- **Activity** says who did it and with what: "Sam through Claude on my laptop restarted shop-web".
- **Limits:** the present limit per minute for API keys counts here too, for each key.
- **A plugin, "AI apps".** The platform admin can switch it off for everybody and an owner for one team. All keys stop working while it is off. Owners see in Members how many AI apps each person has connected, and can disconnect them.
- **The `tetra mcp serve` program stays** as it is.
- **The CLI gets the same:** `tetra mcp keys`, `tetra mcp connect NAME [--allow-changes] [--days N]` and `tetra mcp disconnect NAME`.

## Order of building

1. The address, the keys, the AI apps page, Activity and the switch. Works with Claude and Claude Code.
2. Signing in instead of a key, with a page that says which app asks and what it may do. Adds ChatGPT, and whatever else follows the standard.

## Not included

Hosting people's own MCP servers, choosing single tools, a chat inside Tetra, and limiting a key to one project. The last is the most useful to add later.

## Risks

- What an AI app reads goes to the company behind it, such as names, addresses and logs. The page says so before the first key is made.
- Logs can hold text written by strangers that tries to give the AI orders. That is why "Only look" is suggested and changes need two yeses. It lowers the risk, but an AI that is allowed to change things can still be fooled into claiming that the person agreed.
- The address is open to the internet, as the API is already. A wrong key gets the same answer as an expired one.

## Your decisions

1. The design as a whole, and that "per user" means what is written under Why.
2. Both steps, or only step 1 for now. I suggest step 1, then backups, then step 2.
