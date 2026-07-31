# KT Demo: MCP Server for "Agentic AI" Session

A single runnable MCP server with three tool groups, built for a live KT demo:

1. **`send_email`** - warm-up, proves the wiring works.
2. **`create_ticket` / `update_ticket_status` / `list_tickets`** - a shared ticket
   board with a live HTML dashboard at `/dashboard`, so the room watches state
   change in real time.
3. **`list_open_prs` / `get_pr_diff`** - Claude reads and summarizes a real
   GitHub PR. Fixed to one demo repo (`JerinJoe/demo-test`, the server's own
   code is what gets opened as the PR) and **read-only by design** - no
   `post_comment`/approve tool exists, so a shared demo server can't be used
   to spam or approve a real PR. Good for a dev-heavy audience; shows the
   read -> reason -> summarize loop.

Transport is **Streamable HTTP** (the current MCP transport - SSE was
deprecated in the March 2025 spec), served at `/mcp`.

## 1. Setup

```bash
cd kt-mcp-demo
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```

Edit `.env`:

- **Email**: for Gmail, set `SMTP_USER` to your Gmail address and
  `SMTP_PASSWORD` to a 16-character **App Password**
  (Google Account -> Security -> 2-Step Verification -> App passwords).
  Your normal Gmail password will not work.
- **GitHub**: no credential is required for the demo repo to be readable -
  `JerinJoe/demo-test` is public, and unauthenticated GitHub API calls just
  get a lower rate limit (60/hr vs 5000/hr). Set `GITHUB_TOKEN` to a
  read-only classic PAT (`public_repo` scope) only if you're worried about
  hitting that limit with a room full of people polling `list_open_prs`.

You can skip the email block if you're only demoing that day's subset of
tools - the tool will just return a clear error instead of crashing.

Everyone in the room hits this **same shared server** through your one
ngrok URL - there's no per-user login. `send_email` always sends *from* the
identity in your `.env`, and the GitHub tools always read the same fixed
repo. Attendees only supply the parts that make it feel like "their" action:
the email recipient/body, or which open PR to look at.

## 2. Run the server

```bash
python server.py
```

You should see it start on `http://0.0.0.0:8000`. Sanity check in a browser:

- `http://localhost:8000/dashboard` -> empty ticket board
- `http://localhost:8000/mcp` -> should respond (not a browsable page, but
  shouldn't 404/connection-refused)

## 3. Expose it with ngrok

```bash
ngrok http 8000
```

Copy the `https://xxxxx.ngrok-free.app` URL it prints. This is the visual
"aha" moment worth narrating live: Claude's cloud infrastructure will reach
your laptop through this tunnel, not through the audience member's browser.

A couple of things worth knowing about the tunnel before you're live:

- Anyone with the URL can call your tools while the tunnel is up - there's no
  auth in this demo server (see "On auth" below). Don't leave it running
  unattended.
- Free ngrok URLs change every time you restart ngrok, so if you restart it
  mid-session you'll need to re-paste the URL into the connector settings.

## 4. Register as a custom connector in Claude.ai

1. Go to **Settings -> Connectors**.
2. Click **Add custom connector**.
3. Paste `https://xxxxx.ngrok-free.app/mcp` (note the `/mcp` suffix).
4. Click **Add**, then enable it in a chat.

## 5. Demo script

1. **Discovery** - ask "What tools do you have access to?" so the room sees
   Claude read your tool schemas before doing anything.
2. **Tier 1** - "Send an email to `<real address>` letting them know the demo
   is starting." One tool call, proves the pipe works.
3. **Tier 2 (centerpiece)** - project `/dashboard` on the screen, then ask
   Claude something like: "Create three tickets from this list of requests:
   [fix login bug - high priority, update the FAQ page, set up the new
   laptop for the intern], then mark the FAQ one as in progress." Watch the
   board update live as each tool call lands.
4. **Tier 3** - "Is there an open PR to review? If so, summarize what
   changed." Claude calls `list_open_prs`, finds the PR that adds this very
   server's code to `demo-test`, then calls `get_pr_diff` and walks the room
   through the diff. Good beat to say out loud: this is deliberately
   read-only - there's no comment/approve tool wired up, so nothing anyone
   asks for here can write back to the repo.
5. **Audience participation** - hand your laptop (or have someone else add
   the same connector) and let 1-2 people type their own ticket/PR-summary
   request. Since nothing here needs a personal credential, anyone can drive
   it immediately - no setup, no secrets.

## Setting up the demo PR

`list_open_prs`/`get_pr_diff` need something real to look at. The plan: push
this folder's contents to `https://github.com/JerinJoe/demo-test.git` on a
branch and open a PR against it, so the "PR to review" is this server's own
code. That's a one-time setup step you do before the session (not something
attendees trigger) - see the repo owner's own notes for the push/PR steps.

## On auth

This server has **no authentication** - anyone with the ngrok URL can call
every tool. That's a deliberate simplification for a live demo (per
Anthropic's own guidance: you don't need OAuth to build/test a connector).
Call this out explicitly to the audience, and mention that a real deployed
connector would sit behind OAuth so Claude has to authenticate as a specific
user before it can act on their behalf.

## Why the tool schemas look the way they do

Worth narrating as you show `server.py`:

- Parameter names read like plain English (`recipient_email`, not `to_addr`)
  because the model matches them against what the user actually said.
- Every field has a `description` with an example value - that's what the
  model reads to decide what to extract from the conversation and how to
  format it.
- `priority` and `new_status` are `Literal[...]` enums, not free strings -
  removes a whole class of guessing.
- The GitHub repo is hardcoded server-side (`DEMO_GITHUB_REPO`), not a tool
  parameter - the model never has to get an `owner/repo` string right, and a
  room full of people can't accidentally point it at someone else's project.
- `list_open_prs` and `get_pr_diff` are separate tools on purpose, even
  though one mega-tool would be less code - splitting them forces the agent
  loop (list -> pick -> read -> summarize) to actually happen, which is also
  better theater live. There is deliberately no write tool (comment/approve)
  in this GitHub group at all.
- Each tool has `annotations` (`readOnlyHint`, `destructiveHint`,
  `openWorldHint`) - point out that these are hints the LLM and client UI use
  to reason about risk, e.g. flagging that a tool call will affect the outside
  world.

## Limits worth mentioning live

- Custom connector tool calls must complete within 5 minutes.
- Tool responses are capped around 30k tokens - `get_pr_diff` truncates large
  diffs to stay well under that rather than dumping a raw diff.
