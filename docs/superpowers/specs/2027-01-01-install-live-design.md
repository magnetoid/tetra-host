# Installing from the marketplace, seen live

Status: approved 2027-01-01.

## Why

"Install" holds one request open until Docker has downloaded and started everything. For minutes the window shows
nothing, a proxy can cut the request off, and when it fails only one sentence is left.

## What the person sees

In the same window, after "Install": four steps with how long each took (**Prepare, Download, Start, Check**), the log
line by line as Docker writes it, and the total. "You can close this window. The installation goes on." The same
installation is under Deployments of the app.

- Check looks whether the app really runs. An app that keeps stopping fails, with its last lines in the log. One that
  is only slow is left alone: "still starting".
- When it fails, the log and the reason stay, with "Try again". What was made on the server is removed.
- Passwords that the panel made never reach the log.
- `tetra apps install` prints the same log live. AI apps read it with `get_deployment`.

## Approaches

1. **A `Deployment` from the first moment, worked on in the background** (chosen). Steps, log, the page that follows
   them, the stream for the CLI and the clean-up after a restart exist already.
2. A table and a stream of its own for installations. A second system beside the first.
3. Keep the request open and stream the answer. Ends when the window closes.

## How

- `POST /apps/install` takes `wait` (default `true`: as before, for clients that don't know better). With `false` it
  answers as soon as everything that can be refused was checked and the place is taken, with `deployment_id`,
  `placed_in` and `environment`.
- The work runs through `deploys/running.py`, with sessions of its own.
- Download is `docker compose pull`, Start is `up -d`, both with their output read line by line.
- A failed installation leaves its row, its service in the project and its log; the stack, the record and the quota go.
  The same name can be installed again by the same team, also from "Try again".
- The panel stopped in the middle: the row says so, and the unfinished installation is taken back as today. The place
  isn't given back before that, or nobody would find the stack again.
